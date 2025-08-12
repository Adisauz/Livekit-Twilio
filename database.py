import sqlite3
import json
from datetime import datetime
from typing import Optional, List, Dict, Any
import os

class CallDatabase:
    def __init__(self, db_path: str = "call_history.db"):
        self.db_path = db_path
        self.init_database()
    
    def init_database(self):
        """Initialize the database with required tables"""
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            
            # Table for phone numbers and customer info
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS customers (
                    phone_number TEXT PRIMARY KEY,
                    name TEXT,
                    email TEXT,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            
            # Table for call sessions
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS call_sessions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    phone_number TEXT,
                    session_id TEXT UNIQUE,
                    started_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    ended_at TIMESTAMP,
                    status TEXT DEFAULT 'active',
                    call_purpose TEXT,
                    FOREIGN KEY (phone_number) REFERENCES customers (phone_number)
                )
            """)
            
            # Table for conversation messages
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS conversation_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT,
                    speaker TEXT,  -- 'agent' or 'customer'
                    message TEXT,
                    timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    metadata TEXT,  -- JSON string for additional data
                    FOREIGN KEY (session_id) REFERENCES call_sessions (session_id)
                )
            """)
            
            # Table for appointments/scheduling
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS appointments (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    phone_number TEXT,
                    appointment_date TEXT,
                    appointment_time TEXT,
                    status TEXT DEFAULT 'scheduled',
                    notes TEXT,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (phone_number) REFERENCES customers (phone_number)
                )
            """)
            
            conn.commit()
    
    def add_or_update_customer(self, phone_number: str, name: str = None, email: str = None) -> None:
        """Add a new customer or update existing one"""
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            
            cursor.execute("""
                INSERT OR REPLACE INTO customers (phone_number, name, email, updated_at)
                VALUES (?, ?, ?, CURRENT_TIMESTAMP)
            """, (phone_number, name, email))
            
            conn.commit()
    
    def get_customer_info(self, phone_number: str) -> Optional[Dict[str, Any]]:
        """Get customer information by phone number"""
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            
            cursor.execute("""
                SELECT phone_number, name, email, created_at, updated_at
                FROM customers 
                WHERE phone_number = ?
            """, (phone_number,))
            
            row = cursor.fetchone()
            if row:
                return {
                    "phone_number": row[0],
                    "name": row[1],
                    "email": row[2],
                    "created_at": row[3],
                    "updated_at": row[4]
                }
            return None
    
    def start_call_session(self, phone_number: str, session_id: str, call_purpose: str = None) -> None:
        """Start a new call session"""
        # Ensure customer exists
        if not self.get_customer_info(phone_number):
            self.add_or_update_customer(phone_number)
        
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            
            cursor.execute("""
                INSERT INTO call_sessions (phone_number, session_id, call_purpose)
                VALUES (?, ?, ?)
            """, (phone_number, session_id, call_purpose))
            
            conn.commit()
    
    def end_call_session(self, session_id: str, status: str = "completed") -> None:
        """End a call session"""
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            
            cursor.execute("""
                UPDATE call_sessions 
                SET ended_at = CURRENT_TIMESTAMP, status = ?
                WHERE session_id = ?
            """, (status, session_id))
            
            conn.commit()
    
    def add_conversation_message(self, session_id: str, speaker: str, message: str, metadata: Dict = None) -> None:
        """Add a message to conversation history"""
        metadata_json = json.dumps(metadata) if metadata else None
        
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            
            cursor.execute("""
                INSERT INTO conversation_history (session_id, speaker, message, metadata)
                VALUES (?, ?, ?, ?)
            """, (session_id, speaker, message, metadata_json))
            
            conn.commit()
    
    def get_conversation_history(self, phone_number: str, limit: int = 50) -> List[Dict[str, Any]]:
        """Get conversation history for a phone number"""
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            
            cursor.execute("""
                SELECT ch.speaker, ch.message, ch.timestamp, ch.metadata, cs.call_purpose
                FROM conversation_history ch
                JOIN call_sessions cs ON ch.session_id = cs.session_id
                WHERE cs.phone_number = ?
                ORDER BY ch.timestamp DESC
                LIMIT ?
            """, (phone_number, limit))
            
            rows = cursor.fetchall()
            history = []
            
            for row in rows:
                metadata = json.loads(row[3]) if row[3] else {}
                history.append({
                    "speaker": row[0],
                    "message": row[1],
                    "timestamp": row[2],
                    "metadata": metadata,
                    "call_purpose": row[4]
                })
            
            return history
    
    def get_previous_conversations_summary(self, phone_number: str) -> str:
        """Get a summary of previous conversations for context"""
        history = self.get_conversation_history(phone_number, limit=10)
        
        if not history:
            return "No previous conversation history found."
        
        summary = f"Previous conversations with {phone_number}:\n"
        for msg in reversed(history[-5:]):  # Last 5 messages, chronological order
            timestamp = datetime.fromisoformat(msg['timestamp']).strftime("%Y-%m-%d %H:%M")
            summary += f"[{timestamp}] {msg['speaker']}: {msg['message']}\n"
        
        return summary
    
    def has_previous_conversations(self, phone_number: str) -> bool:
        """Check if customer has any previous conversation history"""
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            
            cursor.execute("""
                SELECT COUNT(*) FROM conversation_history ch
                JOIN call_sessions cs ON ch.session_id = cs.session_id
                WHERE cs.phone_number = ?
            """, (phone_number,))
            
            count = cursor.fetchone()[0]
            return count > 0
    
    def add_appointment(self, phone_number: str, appointment_date: str, appointment_time: str, notes: str = None) -> None:
        """Add an appointment for a customer"""
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            
            cursor.execute("""
                INSERT INTO appointments (phone_number, appointment_date, appointment_time, notes)
                VALUES (?, ?, ?, ?)
            """, (phone_number, appointment_date, appointment_time, notes))
            
            conn.commit()
    
    def get_upcoming_appointments(self, phone_number: str) -> List[Dict[str, Any]]:
        """Get upcoming appointments for a customer"""
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            
            cursor.execute("""
                SELECT appointment_date, appointment_time, status, notes, created_at
                FROM appointments 
                WHERE phone_number = ? AND status = 'scheduled'
                ORDER BY appointment_date, appointment_time
            """, (phone_number,))
            
            rows = cursor.fetchall()
            appointments = []
            
            for row in rows:
                appointments.append({
                    "date": row[0],
                    "time": row[1],
                    "status": row[2],
                    "notes": row[3],
                    "created_at": row[4]
                })
            
            return appointments

    def get_latest_appointment(self, phone_number: str) -> Optional[Dict[str, Any]]:
        """Return the most recently created scheduled appointment for a number."""
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                SELECT id, appointment_date, appointment_time, status, notes, created_at
                FROM appointments
                WHERE phone_number = ? AND status = 'scheduled'
                ORDER BY created_at DESC
                LIMIT 1
                """,
                (phone_number,),
            )
            row = cursor.fetchone()
            if not row:
                return None
            return {
                "id": row[0],
                "date": row[1],
                "time": row[2],
                "status": row[3],
                "notes": row[4],
                "created_at": row[5],
            }

    def update_latest_appointment(
        self,
        phone_number: str,
        appointment_date: Optional[str] = None,
        appointment_time: Optional[str] = None,
        notes: Optional[str] = None,
    ) -> bool:
        """Update fields of the latest scheduled appointment. Returns True if updated."""
        latest = self.get_latest_appointment(phone_number)
        if not latest:
            return False
        fields = []
        params: List[Any] = []  # type: ignore[name-defined]
        if appointment_date is not None:
            fields.append("appointment_date = ?")
            params.append(appointment_date)
        if appointment_time is not None:
            fields.append("appointment_time = ?")
            params.append(appointment_time)
        if notes is not None:
            fields.append("notes = ?")
            params.append(notes)
        if not fields:
            return False
        params.append(latest["id"])  # where id = ?
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            cursor.execute(f"UPDATE appointments SET {', '.join(fields)} WHERE id = ?", params)
            conn.commit()
        return True

    def clear_all(self) -> None:
        """Delete ALL data from all tables (irreversible)."""
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            cursor.execute("DELETE FROM conversation_history")
            cursor.execute("DELETE FROM call_sessions")
            cursor.execute("DELETE FROM appointments")
            cursor.execute("DELETE FROM customers")
            conn.commit()

# Global database instance
db = CallDatabase()

# Convenience functions
def get_customer_context(phone_number: str) -> Dict[str, Any]:
    """Get full customer context including info, history, and appointments"""
    customer_info = db.get_customer_info(phone_number)
    has_history = db.has_previous_conversations(phone_number)
    conversation_summary = db.get_previous_conversations_summary(phone_number) if has_history else None
    appointments = db.get_upcoming_appointments(phone_number)
    
    return {
        "customer_info": customer_info,
        "has_previous_conversations": has_history,
        "conversation_summary": conversation_summary,
        "upcoming_appointments": appointments,
        "is_new_customer": customer_info is None
    } 

def clear_database() -> None:
    """Programmatic way to wipe the database without prompts."""
    db.clear_all()