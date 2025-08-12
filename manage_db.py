#!/usr/bin/env python3
"""
Database management script for call history and customer data
"""

import sys
import json
from database import db, get_customer_context
from datetime import datetime

def list_customers():
    """List all customers in the database"""
    import sqlite3
    
    with sqlite3.connect(db.db_path) as conn:
        cursor = conn.cursor()
        cursor.execute("""
            SELECT c.phone_number, c.name, c.email, c.created_at,
                   COUNT(cs.id) as total_calls,
                   MAX(cs.started_at) as last_call
            FROM customers c
            LEFT JOIN call_sessions cs ON c.phone_number = cs.phone_number
            GROUP BY c.phone_number
            ORDER BY c.created_at DESC
        """)
        
        customers = cursor.fetchall()
        
        if not customers:
            print("No customers found in database.")
            return
        
        print("\n📋 CUSTOMERS DATABASE")
        print("=" * 80)
        print(f"{'Phone Number':<15} {'Name':<20} {'Email':<25} {'Calls':<6} {'Last Call':<19}")
        print("-" * 80)
        
        for customer in customers:
            phone, name, email, created, call_count, last_call = customer
            name = name or "Unknown"
            email = email or "N/A"
            last_call_str = last_call[:19] if last_call else "Never"
            
            print(f"{phone:<15} {name:<20} {email:<25} {call_count:<6} {last_call_str:<19}")

def view_conversation_history(phone_number: str):
    """View conversation history for a specific phone number"""
    customer_context = get_customer_context(phone_number)
    
    if customer_context['is_new_customer']:
        print(f"❌ No customer found with phone number: {phone_number}")
        return
    
    customer_info = customer_context['customer_info']
    print(f"\n📞 CONVERSATION HISTORY FOR {customer_info.get('name', 'Unknown')} ({phone_number})")
    print("=" * 80)
    
    if not customer_context['has_previous_conversations']:
        print("No conversation history found.")
        return
    
    history = db.get_conversation_history(phone_number, limit=100)
    
    current_session = None
    for msg in reversed(history):  # Show chronologically
        # Group by session
        timestamp = datetime.fromisoformat(msg['timestamp'])
        
        if current_session != msg.get('call_purpose'):
            current_session = msg.get('call_purpose', 'Unknown')
            print(f"\n📋 Call Session: {current_session}")
            print("-" * 40)
        
        speaker_icon = "🤖" if msg['speaker'] == 'agent' else "👤" if msg['speaker'] == 'customer' else "⚙️"
        time_str = timestamp.strftime("%Y-%m-%d %H:%M:%S")
        
        print(f"{speaker_icon} [{time_str}] {msg['speaker'].title()}: {msg['message']}")

def add_test_customer(phone_number: str, name: str = None, email: str = None):
    """Add a test customer to the database"""
    db.add_or_update_customer(phone_number, name, email)
    print(f"✅ Added/Updated customer: {phone_number} (Name: {name}, Email: {email})")

def add_test_appointment(phone_number: str, date: str, time: str, notes: str = None):
    """Add a test appointment"""
    db.add_appointment(phone_number, date, time, notes)
    print(f"✅ Added appointment for {phone_number}: {date} at {time}")

def clear_database():
    """Clear all data from database (for testing)"""
    confirm = input("⚠️  Are you sure you want to clear ALL data? Type 'YES' to confirm: ")
    if confirm == "YES":
        import sqlite3
        with sqlite3.connect(db.db_path) as conn:
            cursor = conn.cursor()
            cursor.execute("DELETE FROM conversation_history")
            cursor.execute("DELETE FROM call_sessions")
            cursor.execute("DELETE FROM appointments")
            cursor.execute("DELETE FROM customers")
            conn.commit()
        print("✅ Database cleared!")
    else:
        print("❌ Operation cancelled.")

def show_stats():
    """Show database statistics"""
    import sqlite3
    
    with sqlite3.connect(db.db_path) as conn:
        cursor = conn.cursor()
        
        # Get counts
        cursor.execute("SELECT COUNT(*) FROM customers")
        customer_count = cursor.fetchone()[0]
        
        cursor.execute("SELECT COUNT(*) FROM call_sessions")
        session_count = cursor.fetchone()[0]
        
        cursor.execute("SELECT COUNT(*) FROM conversation_history")
        message_count = cursor.fetchone()[0]
        
        cursor.execute("SELECT COUNT(*) FROM appointments")
        appointment_count = cursor.fetchone()[0]
        
        # Get recent activity
        cursor.execute("""
            SELECT cs.started_at 
            FROM call_sessions cs 
            ORDER BY cs.started_at DESC 
            LIMIT 1
        """)
        last_call = cursor.fetchone()
        last_call_str = last_call[0] if last_call else "Never"
        
        print("\n📊 DATABASE STATISTICS")
        print("=" * 40)
        print(f"Total Customers: {customer_count}")
        print(f"Total Call Sessions: {session_count}")
        print(f"Total Messages: {message_count}")
        print(f"Total Appointments: {appointment_count}")
        print(f"Last Call: {last_call_str}")

def main():
    if len(sys.argv) < 2:
        print("📞 Call History Database Manager")
        print("\nUsage:")
        print("  python manage_db.py list                              # List all customers")
        print("  python manage_db.py history <phone_number>            # View conversation history")
        print("  python manage_db.py add <phone_number> [name] [email] # Add customer")
        print("  python manage_db.py appointment <phone> <date> <time> # Add appointment")
        print("  python manage_db.py stats                             # Show statistics")
        print("  python manage_db.py clear                             # Clear database")
        print("\nExamples:")
        print("  python manage_db.py list")
        print("  python manage_db.py history +919022792560")
        print("  python manage_db.py add +919022792560 'John Doe' 'john@example.com'")
        print("  python manage_db.py appointment +919022792560 '2024-01-15' '14:30'")
        return
    
    command = sys.argv[1].lower()
    
    if command == "list":
        list_customers()
    
    elif command == "history":
        if len(sys.argv) < 3:
            print("❌ Please provide a phone number")
            return
        view_conversation_history(sys.argv[2])
    
    elif command == "add":
        if len(sys.argv) < 3:
            print("❌ Please provide a phone number")
            return
        phone = sys.argv[2]
        name = sys.argv[3] if len(sys.argv) > 3 else None
        email = sys.argv[4] if len(sys.argv) > 4 else None
        add_test_customer(phone, name, email)
    
    elif command == "appointment":
        if len(sys.argv) < 5:
            print("❌ Usage: python manage_db.py appointment <phone> <date> <time>")
            return
        phone, date, time = sys.argv[2], sys.argv[3], sys.argv[4]
        notes = sys.argv[5] if len(sys.argv) > 5 else None
        add_test_appointment(phone, date, time, notes)
    
    elif command == "stats":
        show_stats()
    
    elif command == "clear":
        clear_database()
    
    else:
        print(f"❌ Unknown command: {command}")

if __name__ == "__main__":
    main() 