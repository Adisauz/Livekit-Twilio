import os
import sys
import asyncio
import logging
import atexit
from typing import AsyncIterable
from datetime import datetime, timedelta
from dotenv import load_dotenv

from livekit.agents import (
    Agent,
    AgentSession,
    JobContext,
    WorkerOptions,
    cli,
    AutoSubscribe,
    RoomInputOptions,
    RoomOutputOptions,
)

from livekit.plugins import openai, deepgram, cartesia, silero
from database import db, get_customer_context
import json
from uuid import uuid4

# Windows asyncio policy for reliable IOCP
if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())

load_dotenv()
logger = logging.getLogger("livekit-agent")

# Per-call state
conversation_messages: list[dict[str, str]] = []
summary_printed = False
end_of_call_event: asyncio.Event | None = None


def print_manual_summary(messages: list):
    """Fallback summary if AI fails or app exits unexpectedly."""
    global summary_printed
    if summary_printed:
        return
    print("\n" + "🚨" * 60)
    print("📋 EMERGENCY SUMMARY (fallback)…")
    print("🚨" * 60)
    for i, msg in enumerate(messages, 1):
        icon = "🤖" if msg["speaker"] == "Agent" else "👤"
        print(f"{i}. {icon} {msg['speaker']}: {msg['message']}")
    customer_msgs = [m["message"] for m in messages if m["speaker"] == "Customer"]
    if customer_msgs:
        print("\n🎯 BASIC SUMMARY:")
        print(f"Customer mentioned: {'; '.join(customer_msgs[:3])}")
        print(f"Total customer turns: {len(customer_msgs)}")
    else:
        print("\n⚠️ No customer transcripts captured.")
    summary_printed = True

@atexit.register
def ensure_summary_on_exit():
    """Make sure we always print a summary before shutdown."""
    if not summary_printed and conversation_messages:
        print_manual_summary(conversation_messages)

async def process_call_summary(messages: list) -> str | None:
    """Generate AI-powered summary after call ends (uses OpenAI)."""
    global summary_printed
    # Skip if already summarized or nothing to summarize
    if summary_printed or not messages:
        return None
    print("\n=== Final Transcript ===")
    for line in messages:
        print(f"{line['speaker']}: {line['message']}")
    try:
        from openai import OpenAI
        client = OpenAI(api_key=os.getenv("OPENAI_API_KEY"))
        conversation_text = "\n".join(f"{m['speaker']}: {m['message']}" for m in messages)
        prompt = (
            "Summarize the following conversation between an Agent and a Customer. "
            "Capture both sides (Agent and Customer), the goal, key details (dates, times, locations, people), "
            "any preferences/constraints, and the current outcome or next steps.\n\n"
            f"Conversation:\n{conversation_text}\n\n"
            "Write a concise summary."
        )
        resp = client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[{"role": "user", "content": prompt}],
            max_tokens=220,
            temperature=0.3,
        )
        print("\nSummary:")
        summary_text = resp.choices[0].message.content.strip()
        print(summary_text)
        summary_printed = True
        return summary_text
    except Exception as e:
        print(f"\nSummary unavailable ({e}).")
        # Fallback minimal summary
        customer_only = [m["message"] for m in messages if m["speaker"] == "Customer"]
        print("\nFallback summary:")
        if customer_only:
            fallback = f"Customer provided {len(customer_only)} turn(s). Key mentions: {'; '.join(customer_only[:3])}"
            print(fallback)
            summary_printed = True
            return fallback
        else:
            print("No customer speech captured.")
            summary_printed = True
            return "No customer speech captured."

# === FAST/RELIABLE CONFIG ===
# - Use base Agent (no structured-output overrides)
# - Keep only committed speech handlers (final text)
# - Disable interim STT results to reduce traffic/latency
# - Avoid log-based capture and extra event listeners

async def entrypoint(ctx: JobContext):
    global conversation_messages, end_of_call_event

    conversation_messages.clear()
    end_of_call_event = asyncio.Event()
    # Session/call identifiers
    session_id = str(uuid4())
    phone_number = None
    call_purpose = None

    # Env check (LLM required for agent replies)
    required_env_vars = ["LIVEKIT_URL", "LIVEKIT_API_KEY", "LIVEKIT_API_SECRET", "OPENAI_API_KEY"]
    missing = [v for v in required_env_vars if not os.getenv(v)]
    if missing:
        raise ValueError(f"Missing environment variables: {', '.join(missing)}")

    logger.info("Starting Booking Assistant (lean mode)")

    await ctx.connect(auto_subscribe=AutoSubscribe.AUDIO_ONLY)

    # Try to extract phone number and purpose from dispatch metadata/room
    try:
        md = json.loads(ctx.job.metadata) if getattr(ctx.job, "metadata", None) else {}
        phone_number = md.get("phone_number") or md.get("caller") or None
        call_purpose = md.get("call_purpose") or "booking"
    except Exception:
        call_purpose = "booking"

    # Fetch prior customer context (if any)
    prior_context = None
    upcoming = []
    if phone_number:
        try:
            prior = get_customer_context(phone_number)
            if prior.get("has_previous_conversations"):
                prior_context = prior.get("conversation_summary")
            upcoming = prior.get("upcoming_appointments") or []
        except Exception:
            pass

    session = AgentSession(
        # Let STT handle endpointing; simpler and often more robust across environments
        use_tts_aligned_transcript=False,
    )

    base_instructions = (
        "You are a friendly booking assistant. "
        "Collect booking details like date, time, place, and number of people. "
        "Once details are collected, confirm them briefly."
    )
    prior_snippet = ""
    if prior_context:
        # Keep prompt compact
        lines = (prior_context or "").splitlines()[-5:]
        prior_snippet = "\n\nPrevious context (for this phone number):\n" + "\n".join(lines)
        prior_snippet += "\n\nWhen prior context exists, first confirm if the user wants to keep or change the previous booking before collecting fresh details."
    if upcoming:
        try:
            appt = upcoming[0]
            place_txt = ""
            party_txt = ""
            try:
                import json as _json
                notes_obj = _json.loads(appt.get('notes') or '{}') if isinstance(appt.get('notes'), str) else (appt.get('notes') or {})
                if isinstance(notes_obj, dict):
                    if notes_obj.get('place'):
                        place_txt = f" at {notes_obj['place']}"
                    if notes_obj.get('party'):
                        party_txt = f" for {notes_obj['party']} people"
            except Exception:
                pass
            prior_snippet += f"\n\nUpcoming appointment on {appt.get('date')} at {appt.get('time')}{place_txt}{party_txt} (status: {appt.get('status')}). Ask if they want to modify it."
        except Exception:
            pass
    instructions = base_instructions + prior_snippet

    # Text cleanup to prevent TTS speaking markdown like **bold**
    def sanitize_tts_text(s: str) -> str:
        s = s.replace("**", "").replace("*", "").replace("__", "").replace("_", "").replace("`", "")
        # collapse extra spaces
        return " ".join(s.split())

    class BookingAgent(Agent):
        async def transcription_node(self, text: AsyncIterable[str], model_settings):  # type: ignore[override]
            async for delta in text:
                yield sanitize_tts_text(delta)

    # Agent with TTS cleanup
    agent = BookingAgent(
        instructions=instructions,
        stt=deepgram.STT(model="nova-2", language="en-US", smart_format=True, interim_results=True),
        llm=openai.LLM(model="gpt-4o-mini", api_key=os.getenv("OPENAI_API_KEY"), temperature=0.6),
        tts=cartesia.TTS(voice="79a125e8-cd45-4c13-8a67-188112f4dd22", language="en"),
    )

    # De-duplicate consecutive identical texts
    last_user = {"text": None}
    last_agent = {"text": None}
    seen_messages: set[str] = set()

    @ctx.room.on("participant_disconnected")
    def on_participant_left(_):
        if not end_of_call_event.is_set():
            end_of_call_event.set()

    # Also finalize on session close
    @session.on("closed")
    def on_session_closed(*_):
        if not end_of_call_event.is_set():
            end_of_call_event.set()

    try:
        await session.start(
        agent=agent,
        room=ctx.room,
        room_input_options=RoomInputOptions(
            audio_enabled=True,
                close_on_disconnect=False,
            ),
            room_output_options=RoomOutputOptions(audio_enabled=True),
        )

        # Persist start of call session if we have a phone number
        if phone_number:
            db.start_call_session(phone_number=phone_number, session_id=session_id, call_purpose=call_purpose)
            # Provide brief prior context to agent prompt if any
            ctx_summary = get_customer_context(phone_number)
            if ctx_summary.get("has_previous_conversations") and ctx_summary.get("conversation_summary"):
                prev = ctx_summary["conversation_summary"].splitlines()
                preview = " ".join(prev[-3:])
                conversation_messages.append({"speaker": "Agent", "message": f"Welcome back! I see prior context: {preview}"})

        # Attach handlers AFTER start so the event bus is ready
        @session.on("user_speech_committed")
        def on_user_speech_committed(text: str):
            t = (text or "").strip()
            if t and t != last_user["text"] and t not in seen_messages:
                conversation_messages.append({"speaker": "Customer", "message": t})
                seen_messages.add(t)
                last_user["text"] = t
                # Print after each user turn
                print("\n=== Transcript so far (after user turn) ===")
                for line in conversation_messages:
                    print(f"{line['speaker']}: {line['message']}")
            if phone_number and t:
                db.add_conversation_message(session_id=session_id, speaker="customer", message=t)

        @session.on("agent_speech_committed")
        def on_agent_speech_committed(text: str):
            t = (text or "").strip()
            if t and t != last_agent["text"] and t not in seen_messages:
                conversation_messages.append({"speaker": "Agent", "message": t})
                seen_messages.add(t)
                last_agent["text"] = t
            if phone_number and t:
                db.add_conversation_message(session_id=session_id, speaker="agent", message=t)

        @session.on("user_input_transcribed")
        def on_user_input_transcribed(ev):
            try:
                is_final = bool(getattr(ev, "is_final", False))
                text = getattr(ev, "transcript", None) or getattr(ev, "text", None)
                t = (text or "").strip()
                if is_final and t and t not in seen_messages:
                    conversation_messages.append({"speaker": "Customer", "message": t})
                    seen_messages.add(t)
                    print("\n=== Transcript so far (after user turn) ===")
                    for line in conversation_messages:
                        print(f"{line['speaker']}: {line['message']}")
                    if phone_number:
                        db.add_conversation_message(session_id=session_id, speaker="customer", message=t)
            except Exception:
                pass

        # Keep it simple: rely on committed and final-transcribed only

        await ctx.wait_for_participant()

        greeting = "Hello! I can help you with your booking. What would you like to book?"
        if prior_context or upcoming:
            # Use a short on-call acknowledgment
            try:
                if upcoming:
                    appt = upcoming[0]
                    place_txt = ""
                    party_txt = ""
                    try:
                        import json as _json
                        notes_obj = _json.loads(appt.get('notes') or '{}') if isinstance(appt.get('notes'), str) else (appt.get('notes') or {})
                        if isinstance(notes_obj, dict):
                            if notes_obj.get('place'):
                                place_txt = f" at {notes_obj['place']}"
                            if notes_obj.get('party'):
                                party_txt = f" for {notes_obj['party']} people"
                    except Exception:
                        pass
                    greeting = (
                        f"Welcome back! I see a booking on {appt.get('date')} at {appt.get('time')}{place_txt}{party_txt}. "
                        "Would you like to keep it or make any changes?"
                    )
                else:
                    greeting = (
                        "Welcome back! I have your previous booking on file. "
                        "Would you like to keep it or make any changes?"
                    )
            except Exception:
                pass
        await session.say(greeting, allow_interruptions=True)
        if greeting not in seen_messages:
            conversation_messages.append({"speaker": "Agent", "message": greeting})
            seen_messages.add(greeting)

        await end_of_call_event.wait()
        # Small grace to allow any last transcripts to arrive
        await asyncio.sleep(2)
        # Proactively print final summary here to avoid watcher shutdown races
        if not summary_printed and conversation_messages:
            summary_text = await process_call_summary(conversation_messages)
            if phone_number and summary_text:
                db.add_conversation_message(session_id=session_id, speaker="agent", message=f"SUMMARY: {summary_text}")
                # Enhanced extraction of fields for updating/creating appointment
                try:
                    # Only use customer messages from current call (exclude agent prior context)
                    customer_messages = [m["message"] for m in conversation_messages if m["speaker"] == "Customer"]
                    text = " ".join(customer_messages)
                    import re, json as _json
                    
                    # Enhanced time regex to capture formats like "1AM", "10PM", "5:30PM", etc.
                    # Search from the end of the text to get the LATEST time mentioned
                    time_matches = list(re.finditer(r"\b(1[0-2]|0?[1-9])(?::([0-5][0-9]))?\s?(AM|PM)\b", text, re.I))
                    if not time_matches:
                        time_matches = list(re.finditer(r"\b([01]?\d|2[0-3]):[0-5]\d\b", text))
                    
                    # Get existing appointment to preserve fields not mentioned in current call
                    existing_appt = db.get_latest_appointment(phone_number) if phone_number else None
                    
                    date_str = None
                    if re.search(r"\btomorrow\b", text, re.I):
                        date_str = (datetime.now() + timedelta(days=1)).strftime("%Y-%m-%d")
                    elif re.search(r"\btoday\b", text, re.I):
                        date_str = datetime.now().strftime("%Y-%m-%d")
                    elif existing_appt and existing_appt.get("date"):
                        # Preserve existing date if not mentioned in current call
                        date_str = existing_appt["date"]
                    
                    # Enhanced place regex to capture restaurant names
                    place_match = (
                        re.search(r"\b(?:at|in|restaurant|named)\s+([A-Za-z][\w\- ]+)\b", text, re.I) or
                        re.search(r"\b(Soho|Manhattan|Brooklyn|Queens|Bronx|[A-Z][a-z]+(?:\s+[A-Z][a-z]+)*)\b", text) or
                        re.search(r"(?:Um,?|And,?)\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+)*)\b", text)
                    )
                    party_match = (
                        re.search(r"\b(?:for|party of|party|and)\s+(\d{1,2})(?:\s+people)?\b", text, re.I) or 
                        re.search(r"\b(\d{1,2})\s+people\b", text, re.I) or
                        re.search(r"\b(one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)\s+people\b", text, re.I)
                    )
                    
                    time_str = None
                    if time_matches:
                        # Get the LAST (most recent) time mentioned
                        time_match = time_matches[-1]
                        hour = time_match.group(1)
                        minute = time_match.group(2) if time_match.group(2) else "00"
                        ampm = time_match.group(3) if time_match.group(3) else ""
                        if ampm:
                            time_str = f"{hour}:{minute} {ampm}"
                        else:
                            time_str = f"{hour}:{minute}"
                    elif existing_appt and existing_appt.get("time"):
                        # Preserve existing time if not mentioned in current call
                        time_str = existing_appt["time"]
                    
                    notes = {}
                    
                    # First, load existing notes to preserve unchanged values
                    if existing_appt and existing_appt.get("notes"):
                        try:
                            existing_notes = _json.loads(existing_appt["notes"]) if isinstance(existing_appt["notes"], str) else existing_appt["notes"]
                            if existing_notes and isinstance(existing_notes, dict):
                                notes = existing_notes.copy()  # Start with existing values
                        except:
                            pass
                    
                    # Override with new values if mentioned in current call
                    if place_match:
                        notes["place"] = place_match.group(1).strip()
                    
                    if party_match:
                        party_str = party_match.group(1)
                        # Convert word numbers to integers
                        word_to_num = {
                            "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
                            "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12
                        }
                        if party_str.lower() in word_to_num:
                            notes["party"] = word_to_num[party_str.lower()]
                        else:
                            notes["party"] = int(party_str)
                    notes_json = _json.dumps(notes) if notes else None
                    # Debug: print extracted data
                    print(f"DEBUG: Extracted - Date: {date_str}, Time: {time_str}, Place: {notes.get('place', 'None')}, Party: {notes.get('party', 'None')}")
                    # Try updating latest appointment; if none, create new when date+time present
                    updated = db.update_latest_appointment(phone_number, appointment_date=date_str, appointment_time=time_str, notes=notes_json)
                    if (not updated) and date_str and time_str:
                        db.add_appointment(phone_number, appointment_date=date_str, appointment_time=time_str, notes=notes_json)
                        print(f"DEBUG: Created new appointment with Date: {date_str}, Time: {time_str}")
                    elif updated:
                        print(f"DEBUG: Updated existing appointment with Date: {date_str}, Time: {time_str}")
                except Exception:
                    pass

    except Exception as e:
        logger.error(f"Session error: {e}")
        print_manual_summary(conversation_messages)
    finally:
        try:
            if phone_number:
                db.end_call_session(session_id=session_id, status="completed")
            if not summary_printed and conversation_messages:
                summary_text = await process_call_summary(conversation_messages)
                if phone_number and summary_text:
                    db.add_conversation_message(session_id=session_id, speaker="agent", message=f"SUMMARY: {summary_text}")
                    try:
                        # Only use customer messages from current call (exclude agent prior context)
                        customer_messages = [m["message"] for m in conversation_messages if m["speaker"] == "Customer"]
                        text = " ".join(customer_messages)
                        import re, json as _json
                        
                        # Enhanced time regex to capture formats like "1AM", "10PM", "5:30PM", etc.
                        # Search from the end of the text to get the LATEST time mentioned
                        time_matches = list(re.finditer(r"\b(1[0-2]|0?[1-9])(?::([0-5][0-9]))?\s?(AM|PM)\b", text, re.I))
                        if not time_matches:
                            time_matches = list(re.finditer(r"\b([01]?\d|2[0-3]):[0-5]\d\b", text))
                        
                        # Get existing appointment to preserve fields not mentioned in current call
                        existing_appt = db.get_latest_appointment(phone_number) if phone_number else None
                        
                        date_str = None
                        if re.search(r"\btomorrow\b", text, re.I):
                            date_str = (datetime.now() + timedelta(days=1)).strftime("%Y-%m-%d")
                        elif re.search(r"\btoday\b", text, re.I):
                            date_str = datetime.now().strftime("%Y-%m-%d")
                        elif existing_appt and existing_appt.get("date"):
                            # Preserve existing date if not mentioned in current call
                            date_str = existing_appt["date"]
                        
                        # Enhanced place regex to capture restaurant names
                        place_match = (
                            re.search(r"\b(?:at|in|restaurant|named)\s+([A-Za-z][\w\- ]+)\b", text, re.I) or
                            re.search(r"\b(Soho|Manhattan|Brooklyn|Queens|Bronx|[A-Z][a-z]+(?:\s+[A-Z][a-z]+)*)\b", text) or
                            re.search(r"(?:Um,?|And,?)\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+)*)\b", text)
                        )
                        party_match = (
                            re.search(r"\b(?:for|party of|party|and)\s+(\d{1,2})(?:\s+people)?\b", text, re.I) or 
                            re.search(r"\b(\d{1,2})\s+people\b", text, re.I) or
                            re.search(r"\b(one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)\s+people\b", text, re.I)
                        )
                        
                        time_str = None
                        if time_matches:
                            # Get the LAST (most recent) time mentioned
                            time_match = time_matches[-1]
                            hour = time_match.group(1)
                            minute = time_match.group(2) if time_match.group(2) else "00"
                            ampm = time_match.group(3) if time_match.group(3) else ""
                            if ampm:
                                time_str = f"{hour}:{minute} {ampm}"
                            else:
                                time_str = f"{hour}:{minute}"
                        elif existing_appt and existing_appt.get("time"):
                            # Preserve existing time if not mentioned in current call
                            time_str = existing_appt["time"]
                        
                        notes = {}
                        
                        # First, load existing notes to preserve unchanged values
                        if existing_appt and existing_appt.get("notes"):
                            try:
                                existing_notes = _json.loads(existing_appt["notes"]) if isinstance(existing_appt["notes"], str) else existing_appt["notes"]
                                if existing_notes and isinstance(existing_notes, dict):
                                    notes = existing_notes.copy()  # Start with existing values
                            except:
                                pass
                        
                        # Override with new values if mentioned in current call
                        if place_match:
                            notes["place"] = place_match.group(1).strip()
                        
                        if party_match:
                            party_str = party_match.group(1)
                            # Convert word numbers to integers
                            word_to_num = {
                                "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
                                "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12
                            }
                            if party_str.lower() in word_to_num:
                                notes["party"] = word_to_num[party_str.lower()]
                            else:
                                notes["party"] = int(party_str)
                        notes_json = _json.dumps(notes) if notes else None
                        # Debug: print extracted data
                        print(f"DEBUG (Finally): Extracted - Date: {date_str}, Time: {time_str}, Place: {notes.get('place', 'None')}, Party: {notes.get('party', 'None')}")
                        updated = db.update_latest_appointment(phone_number, appointment_date=date_str, appointment_time=time_str, notes=notes_json)
                        if (not updated) and date_str and time_str:
                            db.add_appointment(phone_number, appointment_date=date_str, appointment_time=time_str, notes=notes_json)
                            print(f"DEBUG (Finally): Created new appointment with Date: {date_str}, Time: {time_str}")
                        elif updated:
                            print(f"DEBUG (Finally): Updated existing appointment with Date: {date_str}, Time: {time_str}")
                    except Exception:
                        pass
        except Exception:
            print_manual_summary(conversation_messages)

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    cli.run_app(WorkerOptions(entrypoint_fnc=entrypoint, agent_name="telephony_agent"))
