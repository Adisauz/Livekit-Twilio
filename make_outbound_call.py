import asyncio
import os
import json
from dotenv import load_dotenv
from livekit import api
from livekit.protocol.sip import CreateSIPParticipantRequest

load_dotenv()

async def main():
    # Read the trunk ID from .env
    trunk_id = os.getenv("SIP_TRUNK_ID")
    if not trunk_id:
        print("❌ SIP_TRUNK_ID not set in .env. Please add it.")
        return

    # Validate environment variables
    required_vars = ["LIVEKIT_URL", "LIVEKIT_API_KEY", "LIVEKIT_API_SECRET", "TO_NUMBER", "TWILIO_FROM_NUMBER"]
    missing_vars = [var for var in required_vars if not os.getenv(var)]
    if missing_vars:
        raise ValueError(f"Missing required environment variables: {', '.join(missing_vars)}")

    to_number = os.getenv("TO_NUMBER")
    from_number = os.getenv("TWILIO_FROM_NUMBER")
    room_name = "outbound-room"
    agent_name = "telephony_agent"

    lkapi = api.LiveKitAPI()
    
    request = CreateSIPParticipantRequest(
        sip_trunk_id=trunk_id,
        sip_call_to=to_number,
        sip_number=from_number,  # The number to call from
        room_name=room_name,
        participant_identity="sip-caller",
        participant_name="Outbound Caller",
        wait_until_answered=True,
    )
    
    try:
        print(f"📞 Initiating call from {from_number} to {to_number}...")
        print(f"Using trunk: {trunk_id}")
        print(f"Room: {room_name}")
        
        participant = await lkapi.sip.create_sip_participant(request)
        print(f"✅ Call initiated successfully!")
        print(f"Participant ID: {participant.participant_identity}")
        print(f"SIP Call ID: {participant.sip_call_id}")
        
        # Now dispatch the agent to the same room
        print(f"🤖 Dispatching agent '{agent_name}' to room '{room_name}'...")
        
        # Create metadata for the agent
        metadata = {
            "phone_number": to_number,
            "caller_name": "Customer",
            "call_purpose": "appointment_confirmation"
        }
        
        dispatch = await lkapi.agent_dispatch.create_dispatch(
            api.CreateAgentDispatchRequest(
                agent_name=agent_name, 
                room=room_name, 
                metadata=json.dumps(metadata)
            )
        )
        
        print(f"✅ Agent dispatched successfully!")
        print(f"Dispatch ID: {dispatch.id}")
        print(f"🎉 Call connecting with agent - you should hear the greeting soon!")
        
        # Wait a moment for the call to establish
        import time
        time.sleep(3)
        print(f"Call should now have voice from the agent...")
        
    except Exception as e:
        print(f"❌ Error: {e}")
        print(f"Make sure your agent worker is running: python agent.py dev")
    finally:
        await lkapi.aclose()

if __name__ == "__main__":
    asyncio.run(main())