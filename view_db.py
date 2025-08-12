
"""
Complete Database Viewer - Shows all content from the call history database
"""

import sqlite3
import json
from datetime import datetime
from database import db
from typing import List, Dict, Any

def print_section_header(title: str, width: int = 80):
    """Print a formatted section header"""
    print(f"\n{'='*width}")
    print(f"{title:^{width}}")
    print(f"{'='*width}")

def print_table_header(columns: List[str], widths: List[int]):
    """Print formatted table header"""
    header = " | ".join(f"{col:<{width}}" for col, width in zip(columns, widths))
    print(header)
    print("-" * len(header))

def format_timestamp(timestamp_str: str) -> str:
    """Format timestamp for display"""
    if not timestamp_str:
        return "Never"
    try:
        dt = datetime.fromisoformat(timestamp_str)
        return dt.strftime("%Y-%m-%d %H:%M:%S")
    except:
        return timestamp_str[:19] if len(timestamp_str) > 19 else timestamp_str

def truncate_text(text: str, max_length: int) -> str:
    """Truncate text to fit display width"""
    if not text:
        return ""
    return text[:max_length-3] + "..." if len(text) > max_length else text

def view_customers():
    """Display all customers"""
    print_section_header("📋 CUSTOMERS")
    
    with sqlite3.connect(db.db_path) as conn:
        cursor = conn.cursor()
        cursor.execute("""
            SELECT c.phone_number, c.name, c.email, c.created_at, c.updated_at,
                   COUNT(cs.id) as total_calls,
                   COUNT(ch.id) as total_messages,
                   MAX(cs.started_at) as last_call
            FROM customers c
            LEFT JOIN call_sessions cs ON c.phone_number = cs.phone_number
            LEFT JOIN conversation_history ch ON cs.session_id = ch.session_id
            GROUP BY c.phone_number
            ORDER BY c.created_at DESC
        """)
        
        customers = cursor.fetchall()
        
        if not customers:
            print("No customers found.")
            return
        
        # Column widths
        widths = [15, 20, 25, 19, 6, 8, 19]
        columns = ["Phone", "Name", "Email", "Created", "Calls", "Messages", "Last Call"]
        
        print_table_header(columns, widths)
        
        for customer in customers:
            phone, name, email, created, updated, call_count, msg_count, last_call = customer
            
            data = [
                truncate_text(phone, widths[0]),
                truncate_text(name or "Unknown", widths[1]),
                truncate_text(email or "N/A", widths[2]),
                format_timestamp(created)[:widths[3]],
                str(call_count),
                str(msg_count),
                format_timestamp(last_call)[:widths[6]]
            ]
            
            row = " | ".join(f"{item:<{width}}" for item, width in zip(data, widths))
            print(row)

def view_call_sessions():
    """Display all call sessions"""
    print_section_header("📞 CALL SESSIONS")
    
    with sqlite3.connect(db.db_path) as conn:
        cursor = conn.cursor()
        cursor.execute("""
            SELECT cs.id, cs.phone_number, cs.session_id, cs.started_at, cs.ended_at, 
                   cs.status, cs.call_purpose,
                   COUNT(ch.id) as message_count
            FROM call_sessions cs
            LEFT JOIN conversation_history ch ON cs.session_id = ch.session_id
            GROUP BY cs.id
            ORDER BY cs.started_at DESC
        """)
        
        sessions = cursor.fetchall()
        
        if not sessions:
            print("No call sessions found.")
            return
        
        # Column widths
        widths = [4, 15, 12, 19, 19, 10, 15, 8]
        columns = ["ID", "Phone", "Session", "Started", "Ended", "Status", "Purpose", "Messages"]
        
        print_table_header(columns, widths)
        
        for session in sessions:
            session_id, phone, short_session, started, ended, status, purpose, msg_count = session
            
            data = [
                str(session_id),
                truncate_text(phone, widths[1]),
                short_session[:widths[2]],
                format_timestamp(started)[:widths[3]],
                format_timestamp(ended)[:widths[4]] if ended else "Active",
                truncate_text(status, widths[5]),
                truncate_text(purpose or "N/A", widths[6]),
                str(msg_count)
            ]
            
            row = " | ".join(f"{item:<{width}}" for item, width in zip(data, widths))
            print(row)

def view_conversation_history(limit: int = 50):
    """Display recent conversation history"""
    print_section_header(f"💬 RECENT CONVERSATIONS (Last {limit})")
    
    with sqlite3.connect(db.db_path) as conn:
        cursor = conn.cursor()
        cursor.execute("""
            SELECT ch.id, ch.session_id, cs.phone_number, ch.speaker, ch.message, 
                   ch.timestamp, ch.metadata, cs.call_purpose
            FROM conversation_history ch
            JOIN call_sessions cs ON ch.session_id = cs.session_id
            ORDER BY ch.timestamp DESC
            LIMIT ?
        """, (limit,))
        
        messages = cursor.fetchall()
        
        if not messages:
            print("No conversation history found.")
            return
        
        current_session = None
        for msg in reversed(messages):  # Show chronologically
            msg_id, session_id, phone, speaker, message, timestamp, metadata, purpose = msg
            
            # Group by session
            if current_session != session_id:
                current_session = session_id
                print(f"\n📋 Session: {phone} | {purpose or 'Unknown'} | {session_id[:8]}...")
                print("-" * 80)
            
            # Speaker icon
            if speaker == 'agent':
                icon = "🤖"
            elif speaker == 'customer':
                icon = "👤"
            else:
                icon = "⚙️"
            
            time_str = format_timestamp(timestamp)
            
            # Parse metadata if available
            meta_info = ""
            if metadata:
                try:
                    meta_data = json.loads(metadata)
                    if meta_data:
                        meta_info = f" | {meta_data}"
                except:
                    pass
            
            print(f"{icon} [{time_str}] {speaker.title()}: {truncate_text(message, 60)}{meta_info}")

def view_appointments():
    """Display all appointments"""
    print_section_header("📅 APPOINTMENTS")
    
    with sqlite3.connect(db.db_path) as conn:
        cursor = conn.cursor()
        cursor.execute("""
            SELECT a.id, a.phone_number, c.name, a.appointment_date, a.appointment_time, 
                   a.status, a.notes, a.created_at
            FROM appointments a
            LEFT JOIN customers c ON a.phone_number = c.phone_number
            ORDER BY a.appointment_date, a.appointment_time
        """)
        
        appointments = cursor.fetchall()
        
        if not appointments:
            print("No appointments found.")
            return
        
        # Column widths
        widths = [4, 15, 20, 12, 8, 10, 25, 19]
        columns = ["ID", "Phone", "Name", "Date", "Time", "Status", "Notes", "Created"]
        
        print_table_header(columns, widths)
        
        for appointment in appointments:
            app_id, phone, name, date, time, status, notes, created = appointment
            
            data = [
                str(app_id),
                truncate_text(phone, widths[1]),
                truncate_text(name or "Unknown", widths[2]),
                truncate_text(date or "", widths[3]),
                truncate_text(time or "", widths[4]),
                truncate_text(status, widths[5]),
                truncate_text(notes or "", widths[6]),
                format_timestamp(created)[:widths[7]]
            ]
            
            row = " | ".join(f"{item:<{width}}" for item, width in zip(data, widths))
            print(row)

def view_database_info():
    """Display database file information"""
    print_section_header("🗃️ DATABASE INFORMATION")
    
    import os
    
    db_path = db.db_path
    if os.path.exists(db_path):
        size = os.path.getsize(db_path)
        size_kb = size / 1024
        modified = datetime.fromtimestamp(os.path.getmtime(db_path))
        
        print(f"Database File: {db_path}")
        print(f"File Size: {size_kb:.2f} KB ({size} bytes)")
        print(f"Last Modified: {modified.strftime('%Y-%m-%d %H:%M:%S')}")
    else:
        print(f"Database file not found: {db_path}")
    
    # Table counts
    with sqlite3.connect(db.db_path) as conn:
        cursor = conn.cursor()
        
        tables = ['customers', 'call_sessions', 'conversation_history', 'appointments']
        
        print(f"\nTable Statistics:")
        for table in tables:
            cursor.execute(f"SELECT COUNT(*) FROM {table}")
            count = cursor.fetchone()[0]
            print(f"  {table}: {count} records")

def view_all_content():
    """Display all database content"""
    print("🗃️ COMPLETE DATABASE VIEWER")
    print(f"Database: {db.db_path}")
    print(f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    
    view_database_info()
    view_customers()
    view_call_sessions()
    view_conversation_history(limit=100)
    view_appointments()
    
    print_section_header("✅ END OF DATABASE CONTENT")

def search_conversations(search_term: str):
    """Search for specific content in conversations"""
    print_section_header(f"🔍 SEARCH RESULTS FOR: '{search_term}'")
    
    with sqlite3.connect(db.db_path) as conn:
        cursor = conn.cursor()
        cursor.execute("""
            SELECT ch.session_id, cs.phone_number, ch.speaker, ch.message, 
                   ch.timestamp, cs.call_purpose
            FROM conversation_history ch
            JOIN call_sessions cs ON ch.session_id = cs.session_id
            WHERE ch.message LIKE ?
            ORDER BY ch.timestamp DESC
        """, (f"%{search_term}%",))
        
        results = cursor.fetchall()
        
        if not results:
            print("No matching conversations found.")
            return
        
        for result in results:
            session_id, phone, speaker, message, timestamp, purpose = result
            time_str = format_timestamp(timestamp)
            icon = "🤖" if speaker == 'agent' else "👤"
            
            print(f"{icon} [{time_str}] {phone} | {speaker}: {message}")
            print(f"   Session: {session_id[:8]}... | Purpose: {purpose or 'Unknown'}")
            print()

def main():
    """Main function with menu options"""
    import sys
    
    if len(sys.argv) > 1:
        command = sys.argv[1].lower()
        
        if command == "all":
            view_all_content()
        elif command == "customers":
            view_customers()
        elif command == "sessions":
            view_call_sessions()
        elif command == "conversations":
            limit = int(sys.argv[2]) if len(sys.argv) > 2 else 50
            view_conversation_history(limit)
        elif command == "appointments":
            view_appointments()
        elif command == "info":
            view_database_info()
        elif command == "search":
            if len(sys.argv) < 3:
                print("❌ Please provide a search term")
                return
            search_conversations(sys.argv[2])
        else:
            print(f"❌ Unknown command: {command}")
            return
    else:
        print("🗃️ Database Content Viewer")
        print("\nUsage:")
        print("  python view_db.py all                    # Show everything")
        print("  python view_db.py customers              # Show customers only")
        print("  python view_db.py sessions               # Show call sessions")
        print("  python view_db.py conversations [limit]  # Show conversations")
        print("  python view_db.py appointments           # Show appointments")
        print("  python view_db.py info                   # Show database info")
        print("  python view_db.py search <term>          # Search conversations")
        print("\nExamples:")
        print("  python view_db.py all")
        print("  python view_db.py conversations 20")
        print("  python view_db.py search 'appointment'")
        return
    
if __name__ == "__main__":
    main() 