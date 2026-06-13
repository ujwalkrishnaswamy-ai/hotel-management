import os
import sqlite3
from datetime import datetime
from flask import Flask, jsonify, request, render_template, send_from_directory

app = Flask(__name__, template_folder='templates', static_folder='static')
DATABASE = 'hotel_booking.db'

# Ensure directories exist
os.makedirs('templates', exist_ok=True)
os.makedirs('static/css', exist_ok=True)

def dict_factory(cursor, row):
    d = {}
    for idx, col in enumerate(cursor.description):
        d[col[0]] = row[idx]
    return d

def get_db_connection():
    conn = sqlite3.connect(DATABASE)
    conn.row_factory = dict_factory
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn

def init_db():
    if not os.path.exists('schema.sql'):
        print("Error: schema.sql file not found.")
        return
    
    print("Initializing database...")
    with get_db_connection() as conn:
        with open('schema.sql', 'r') as f:
            conn.executescript(f.read())
        conn.commit()
    print("Database initialized successfully.")

# Route to serve the SPA frontend
@app.route('/')
def index():
    return render_template('index.html')

# API Endpoints

# 1. GET /api/rooms/available - List all vacant rooms for given dates
@app.route('/api/rooms/available', methods=['GET'])
def get_available_rooms():
    check_in = request.args.get('check_in')
    check_out = request.args.get('check_out')
    
    # If dates not provided, default to today and tomorrow
    if not check_in:
        check_in = datetime.now().strftime('%Y-%m-%d')
    if not check_out:
        # Tomorrow
        check_out = datetime.fromtimestamp(datetime.now().timestamp() + 86400).strftime('%Y-%m-%d')
        
    conn = get_db_connection()
    cursor = conn.cursor()
    
    # Select rooms that are Available (or Occupied but not overlapping reservation dates) and NOT Maintenance
    # If a room is currently 'Occupied' in the table, it might still be free for future reservation dates.
    # Therefore, checking date overlaps is the ultimate truth.
    cursor.execute("""
        SELECT * FROM Rooms 
        WHERE status != 'Maintenance' 
          AND room_id NOT IN (
              SELECT room_id FROM Reservations 
              WHERE status NOT IN ('Cancelled', 'CheckedOut')
                AND NOT (check_out_date <= ? OR check_in_date >= ?)
          )
    """, (check_in, check_out))
    
    rooms = cursor.fetchall()
    conn.close()
    return jsonify(rooms)

# 2. POST /api/reservations - Create a new reservation
@app.route('/api/reservations', methods=['POST'])
def create_reservation():
    data = request.json
    if not data:
        return jsonify({"error": "Invalid request body"}), 400
        
    name = data.get('guest_name')
    contact = data.get('guest_contact')
    id_proof = data.get('guest_id_proof')
    room_id = data.get('room_id')
    check_in = data.get('check_in_date')
    check_out = data.get('check_out_date')
    add_ons = data.get('add_ons', []) # Array of { service_id, quantity, service_date }
    
    if not all([name, contact, id_proof, room_id, check_in, check_out]):
        return jsonify({"error": "All fields (guest_name, guest_contact, guest_id_proof, room_id, check_in_date, check_out_date) are required"}), 400
        
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        
        # 1. Guest Handling: Add or Retrieve Guest
        cursor.execute("SELECT guest_id FROM Guests WHERE contact = ?", (contact,))
        guest = cursor.fetchone()
        
        if guest:
            guest_id = guest['guest_id']
            # Update repeat guest flag
            cursor.execute("UPDATE Guests SET is_repeat_guest = 1 WHERE guest_id = ?", (guest_id,))
        else:
            cursor.execute("""
                INSERT INTO Guests (name, contact, id_proof, is_repeat_guest) 
                VALUES (?, ?, ?, 0)
            """, (name, contact, id_proof))
            guest_id = cursor.lastrowid
            
        # 2. Room Verification
        cursor.execute("SELECT status, price_per_night FROM Rooms WHERE room_id = ?", (room_id,))
        room = cursor.fetchone()
        if not room:
            return jsonify({"error": "Room not found"}), 404
            
        if room['status'] == 'Maintenance':
            return jsonify({"error": "Room is under maintenance and cannot be booked"}), 400
            
        # Check overlaps
        cursor.execute("""
            SELECT COUNT(*) as count FROM Reservations 
            WHERE room_id = ? 
              AND status NOT IN ('Cancelled', 'CheckedOut')
              AND NOT (check_out_date <= ? OR check_in_date >= ?)
        """, (room_id, check_in, check_out))
        overlap = cursor.fetchone()
        
        if overlap['count'] > 0:
            return jsonify({"error": "Room is already booked for these dates"}), 400
            
        # 3. Create Reservation
        cursor.execute("""
            INSERT INTO Reservations (guest_id, room_id, check_in_date, check_out_date, status)
            VALUES (?, ?, ?, ?, 'Confirmed')
        """, (guest_id, room_id, check_in, check_out))
        reservation_id = cursor.lastrowid
        
        # 4. Add-ons (Services) Handling
        for service in add_ons:
            s_id = service.get('service_id')
            qty = service.get('quantity', 1)
            s_date = service.get('service_date', check_in)
            
            cursor.execute("""
                INSERT INTO ReservationServices (reservation_id, service_id, quantity, service_date)
                VALUES (?, ?, ?, ?)
            """, (reservation_id, s_id, qty, s_date))
            
        conn.commit()
        
        # Get reservation details for response
        cursor.execute("""
            SELECT r.*, rm.room_number, rm.type as room_type, g.name as guest_name
            FROM Reservations r
            JOIN Rooms rm ON r.room_id = rm.room_id
            JOIN Guests g ON r.guest_id = g.guest_id
            WHERE r.reservation_id = ?
        """, (reservation_id,))
        res_details = cursor.fetchone()
        conn.close()
        
        return jsonify({
            "message": "Reservation created successfully",
            "reservation": res_details
        }), 201
        
    except Exception as e:
        return jsonify({"error": str(e)}), 500

# 3. POST /api/payments - Process billing / payments / refunds / cancellations
@app.route('/api/payments', methods=['POST'])
def process_payment():
    data = request.json
    if not data:
        return jsonify({"error": "Invalid request body"}), 400
        
    reservation_id = data.get('reservation_id')
    payment_method = data.get('payment_method', 'Credit Card')
    action = data.get('action', 'PayBill') # 'PayBill' or 'Cancel'
    
    if not reservation_id:
        return jsonify({"error": "reservation_id is required"}), 400
        
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        
        # Get Reservation and Room pricing
        cursor.execute("""
            SELECT r.*, rm.price_per_night, rm.room_number, rm.room_id, g.name as guest_name
            FROM Reservations r
            JOIN Rooms rm ON r.room_id = rm.room_id
            JOIN Guests g ON r.guest_id = g.guest_id
            WHERE r.reservation_id = ?
        """, (reservation_id,))
        res = cursor.fetchone()
        
        if not res:
            return jsonify({"error": "Reservation not found"}), 404
            
        # Calculate stay duration
        check_in_dt = datetime.strptime(res['check_in_date'], '%Y-%m-%d')
        check_out_dt = datetime.strptime(res['check_out_date'], '%Y-%m-%d')
        nights = max(1, (check_out_dt - check_in_dt).days)
        room_charge = nights * res['price_per_night']
        
        # Calculate add-ons
        cursor.execute("""
            SELECT rs.quantity, s.price, s.name
            FROM ReservationServices rs
            JOIN AdditionalServices s ON rs.service_id = s.service_id
            WHERE rs.reservation_id = ?
        """, (reservation_id,))
        addons = cursor.fetchall()
        addons_charge = sum(item['quantity'] * item['price'] for item in addons)
        
        total_bill = room_charge + addons_charge
        
        # Get total amount already paid
        cursor.execute("""
            SELECT SUM(amount) as paid FROM Payments 
            WHERE reservation_id = ? AND status = 'Paid'
        """, (reservation_id,))
        paid_data = cursor.fetchone()
        total_paid = paid_data['paid'] if paid_data['paid'] else 0.0
        
        # Get refunds processed
        cursor.execute("""
            SELECT SUM(ABS(amount)) as refunded FROM Payments 
            WHERE reservation_id = ? AND status = 'Refunded'
        """, (reservation_id,))
        refund_data = cursor.fetchone()
        total_refunded = refund_data['refunded'] if refund_data['refunded'] else 0.0
        
        net_paid = total_paid - total_refunded
        
        if action == 'PayBill':
            if res['status'] == 'Cancelled':
                return jsonify({"error": "Cannot pay bill for a cancelled reservation"}), 400
                
            due_amount = total_bill - net_paid
            if due_amount <= 0:
                return jsonify({
                    "message": "Bill already fully paid",
                    "billing": {
                        "total_bill": total_bill,
                        "paid": net_paid,
                        "due": 0
                    }
                })
                
            # Record payment
            cursor.execute("""
                INSERT INTO Payments (reservation_id, amount, payment_date, payment_method, status)
                VALUES (?, ?, ?, ?, 'Paid')
            """, (reservation_id, due_amount, datetime.now().strftime('%Y-%m-%d'), payment_method))
            
            conn.commit()
            
            return jsonify({
                "message": "Payment processed successfully",
                "payment": {
                    "reservation_id": reservation_id,
                    "amount_paid": due_amount,
                    "payment_method": payment_method,
                    "date": datetime.now().strftime('%Y-%m-%d')
                },
                "billing": {
                    "guest_name": res['guest_name'],
                    "room_number": res['room_number'],
                    "nights": nights,
                    "room_charge": room_charge,
                    "addons_charge": addons_charge,
                    "total_bill": total_bill,
                    "paid": total_bill,
                    "due": 0
                }
            })
            
        elif action == 'Cancel':
            if res['status'] == 'Cancelled':
                return jsonify({"error": "Reservation is already cancelled"}), 400
                
            # Cancellation Policy:
            # - If check_in is today or already passed, cancellation charges apply: 50% of room booking rate.
            # - Add-ons are fully refunded.
            cancellation_fee = room_charge * 0.5
            refund_amount = net_paid - cancellation_fee
            
            # Update reservation status to Cancelled
            cursor.execute("UPDATE Reservations SET status = 'Cancelled' WHERE reservation_id = ?", (reservation_id,))
            
            # If room status is Occupied by this guest, free it up
            # If current date is within reservation dates and reservation was CheckedIn, room was Occupied.
            if res['status'] == 'CheckedIn':
                cursor.execute("UPDATE Rooms SET status = 'Available' WHERE room_id = ?", (res['room_id'],))
                
            # Record refund or additional charge
            if refund_amount > 0:
                # Issue refund
                cursor.execute("""
                    INSERT INTO Payments (reservation_id, amount, payment_date, payment_method, status)
                    VALUES (?, ?, ?, ?, 'Refunded')
                """, (reservation_id, -refund_amount, datetime.now().strftime('%Y-%m-%d'), payment_method))
            elif refund_amount < 0:
                # Guest owes cancellation fee (charge the difference)
                owes = abs(refund_amount)
                cursor.execute("""
                    INSERT INTO Payments (reservation_id, amount, payment_date, payment_method, status)
                    VALUES (?, ?, ?, ?, 'Paid')
                """, (reservation_id, owes, datetime.now().strftime('%Y-%m-%d'), payment_method))
                
            conn.commit()
            
            return jsonify({
                "message": "Reservation cancelled successfully",
                "cancellation_fee": cancellation_fee,
                "refund_issued": max(0, refund_amount),
                "additional_charge_applied": max(0, -refund_amount),
                "status": "Cancelled"
            })
            
        else:
            return jsonify({"error": "Invalid action. Supported: 'PayBill', 'Cancel'"}), 400
            
    except Exception as e:
        return jsonify({"error": str(e)}), 500
    finally:
        conn.close()

# GET /api/reservations/<int:res_id> - Fetch details of a reservation for invoicing/billing
@app.route('/api/reservations/<int:res_id>', methods=['GET'])
def get_reservation_details(res_id):
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        
        cursor.execute("""
            SELECT r.*, rm.price_per_night, rm.room_number, rm.type as room_type, g.name as guest_name, g.contact as guest_contact, g.id_proof as guest_id_proof
            FROM Reservations r
            JOIN Rooms rm ON r.room_id = rm.room_id
            JOIN Guests g ON r.guest_id = g.guest_id
            WHERE r.reservation_id = ?
        """, (res_id,))
        res = cursor.fetchone()
        
        if not res:
            return jsonify({"error": "Reservation not found"}), 404
            
        # Calculate stay duration
        check_in_dt = datetime.strptime(res['check_in_date'], '%Y-%m-%d')
        check_out_dt = datetime.strptime(res['check_out_date'], '%Y-%m-%d')
        nights = max(1, (check_out_dt - check_in_dt).days)
        room_charge = nights * res['price_per_night']
        
        # Calculate add-ons
        cursor.execute("""
            SELECT rs.quantity, rs.service_date, s.price, s.name, s.service_id
            FROM ReservationServices rs
            JOIN AdditionalServices s ON rs.service_id = s.service_id
            WHERE rs.reservation_id = ?
        """, (res_id,))
        services = cursor.fetchall()
        addons_charge = sum(item['quantity'] * item['price'] for item in services)
        
        # Calculate payments
        cursor.execute("""
            SELECT * FROM Payments WHERE reservation_id = ?
        """, (res_id,))
        payments = cursor.fetchall()
        
        total_bill = room_charge + addons_charge
        paid = sum(p['amount'] for p in payments if p['status'] == 'Paid')
        refunded = sum(abs(p['amount']) for p in payments if p['status'] == 'Refunded')
        net_paid = paid - refunded
        
        conn.close()
        return jsonify({
            "reservation": res,
            "nights": nights,
            "room_charge": room_charge,
            "services": services,
            "addons_charge": addons_charge,
            "total_bill": total_bill,
            "payments": payments,
            "net_paid": net_paid,
            "balance_due": max(0.0, total_bill - net_paid)
        })
    except Exception as e:
        return jsonify({"error": str(e)}), 500

# 4. GET /api/guests/{id}/history - Fetch guest history and billing summary
@app.route('/api/guests/<int:guest_id>/history', methods=['GET'])
def get_guest_history(guest_id):
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        
        # Get guest info
        cursor.execute("SELECT * FROM Guests WHERE guest_id = ?", (guest_id,))
        guest = cursor.fetchone()
        if not guest:
            return jsonify({"error": "Guest not found"}), 404
            
        # Get booking history
        cursor.execute("""
            SELECT r.*, rm.room_number, rm.type as room_type, rm.price_per_night
            FROM Reservations r
            JOIN Rooms rm ON r.room_id = rm.room_id
            WHERE r.guest_id = ?
            ORDER BY r.check_in_date DESC
        """, (guest_id,))
        reservations = cursor.fetchall()
        
        history = []
        for res in reservations:
            res_id = res['reservation_id']
            
            # Fetch services for this reservation
            cursor.execute("""
                SELECT rs.quantity, rs.service_date, s.name, s.price
                FROM ReservationServices rs
                JOIN AdditionalServices s ON rs.service_id = s.service_id
                WHERE rs.reservation_id = ?
            """, (res_id,))
            services = cursor.fetchall()
            
            # Fetch payments for this reservation
            cursor.execute("""
                SELECT * FROM Payments WHERE reservation_id = ?
            """, (res_id,))
            payments = cursor.fetchall()
            
            # Compute total charges
            check_in_dt = datetime.strptime(res['check_in_date'], '%Y-%m-%d')
            check_out_dt = datetime.strptime(res['check_out_date'], '%Y-%m-%d')
            nights = max(1, (check_out_dt - check_in_dt).days)
            room_charge = nights * res['price_per_night']
            addons_charge = sum(item['quantity'] * item['price'] for item in services)
            total_bill = room_charge + addons_charge
            
            # Compute net paid
            paid = sum(p['amount'] for p in payments if p['status'] == 'Paid')
            refunded = sum(abs(p['amount']) for p in payments if p['status'] == 'Refunded')
            net_paid = paid - refunded
            
            history.append({
                "reservation_id": res_id,
                "room_number": res['room_number'],
                "room_type": res['room_type'],
                "check_in_date": res['check_in_date'],
                "check_out_date": res['check_out_date'],
                "status": res['status'],
                "nights": nights,
                "room_charge": room_charge,
                "addons_charge": addons_charge,
                "total_bill": total_bill,
                "net_paid": net_paid,
                "balance_due": max(0, total_bill - net_paid),
                "services": services,
                "payments": payments
            })
            
        conn.close()
        return jsonify({
            "guest": guest,
            "history": history
        })
        
    except Exception as e:
        return jsonify({"error": str(e)}), 500

# Additional Helper API Endpoints for Dashboard UI

# GET /api/dashboard/stats - Summary metrics
@app.route('/api/dashboard/stats', methods=['GET'])
def get_dashboard_stats():
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        
        # Room counts
        cursor.execute("SELECT status, COUNT(*) as count FROM Rooms GROUP BY status")
        room_stats = cursor.fetchall()
        
        stats = {
            "Available": 0,
            "Occupied": 0,
            "Maintenance": 0
        }
        for item in room_stats:
            stats[item['status']] = item['count']
            
        # Revenue: Net Paid
        cursor.execute("""
            SELECT 
                SUM(CASE WHEN status = 'Paid' THEN amount ELSE 0 END) -
                SUM(CASE WHEN status = 'Refunded' THEN ABS(amount) ELSE 0 END) as net_rev
            FROM Payments
        """)
        rev_data = cursor.fetchone()
        stats["revenue"] = rev_data['net_rev'] if rev_data['net_rev'] else 0.0
        
        # Pending cleaning jobs
        cursor.execute("SELECT COUNT(*) as count FROM HousekeepingLogs WHERE status = 'Pending'")
        hk_data = cursor.fetchone()
        stats["pending_cleaning"] = hk_data['count'] if hk_data else 0
        
        # Active Check-ins
        cursor.execute("SELECT COUNT(*) as count FROM Reservations WHERE status = 'CheckedIn'")
        check_ins = cursor.fetchone()
        stats["active_guests"] = check_ins['count'] if check_ins else 0
        
        # Recent reservation list
        cursor.execute("""
            SELECT r.reservation_id, g.name as guest_name, rm.room_number, r.check_in_date, r.check_out_date, r.status
            FROM Reservations r
            JOIN Guests g ON r.guest_id = g.guest_id
            JOIN Rooms rm ON r.room_id = rm.room_id
            ORDER BY r.reservation_id DESC
            LIMIT 5
        """)
        stats["recent_reservations"] = cursor.fetchall()
        
        conn.close()
        return jsonify(stats)
        
    except Exception as e:
        return jsonify({"error": str(e)}), 500

# GET /api/services - Get available add-ons list
@app.route('/api/services', methods=['GET'])
def get_services():
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM AdditionalServices")
    services = cursor.fetchall()
    conn.close()
    return jsonify(services)

# GET /api/rooms - Get all rooms
@app.route('/api/rooms', methods=['GET'])
def get_all_rooms():
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM Rooms")
    rooms = cursor.fetchall()
    conn.close()
    return jsonify(rooms)

# GET /api/rooms/<int:room_id>/active-reservation - Get active booking for room
@app.route('/api/rooms/<int:room_id>/active-reservation', methods=['GET'])
def get_room_active_reservation(room_id):
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT reservation_id FROM Reservations 
        WHERE room_id = ? AND status IN ('CheckedIn', 'Confirmed')
        ORDER BY check_in_date ASC LIMIT 1
    """, (room_id,))
    res = cursor.fetchone()
    conn.close()
    if res:
        return jsonify(res)
    else:
        return jsonify({"error": "No active reservation found"}), 404

# GET /api/guests/search - Quick guest autocomplete/search
@app.route('/api/guests/search', methods=['GET'])
def search_guests():
    query = request.args.get('query', '')
    if not query:
        return jsonify([])
        
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT * FROM Guests 
        WHERE name LIKE ? OR contact LIKE ?
        LIMIT 10
    """, (f"%{query}%", f"%{query}%"))
    guests = cursor.fetchall()
    conn.close()
    return jsonify(guests)

# POST /api/reservations/<id>/checkin - Check-in Guest
@app.route('/api/reservations/<int:res_id>/checkin', methods=['POST'])
def checkin_guest(res_id):
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        
        # Verify reservation
        cursor.execute("SELECT room_id, status FROM Reservations WHERE reservation_id = ?", (res_id,))
        res = cursor.fetchone()
        if not res:
            return jsonify({"error": "Reservation not found"}), 404
            
        if res['status'] != 'Confirmed':
            return jsonify({"error": f"Cannot check in from reservation status: {res['status']}"}), 400
            
        cursor.execute("UPDATE Reservations SET status = 'CheckedIn' WHERE reservation_id = ?", (res_id,))
        cursor.execute("UPDATE Rooms SET status = 'Occupied' WHERE room_id = ?", (res['room_id'],))
        
        conn.commit()
        conn.close()
        return jsonify({"message": "Checked in successfully"})
    except Exception as e:
        return jsonify({"error": str(e)}), 500

# POST /api/reservations/<id>/checkout - Check-out Guest
@app.route('/api/reservations/<int:res_id>/checkout', methods=['POST'])
def checkout_guest(res_id):
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        
        # Verify reservation
        cursor.execute("SELECT room_id, status FROM Reservations WHERE reservation_id = ?", (res_id,))
        res = cursor.fetchone()
        if not res:
            return jsonify({"error": "Reservation not found"}), 404
            
        if res['status'] != 'CheckedIn':
            return jsonify({"error": "Reservation status must be CheckedIn to perform checkout"}), 400
            
        cursor.execute("UPDATE Reservations SET status = 'CheckedOut' WHERE reservation_id = ?", (res_id,))
        cursor.execute("UPDATE Rooms SET status = 'Maintenance' WHERE room_id = ?", (res['room_id'],))
        
        # Assign a random housekeeping staff
        cursor.execute("SELECT employee_id FROM Employees WHERE role = 'Housekeeping' ORDER BY RANDOM() LIMIT 1")
        hk_staff = cursor.fetchone()
        emp_id = hk_staff['employee_id'] if hk_staff else 2 # Default to Sarah Wilson
        
        cursor.execute("""
            INSERT INTO HousekeepingLogs (room_id, employee_id, service_date, status)
            VALUES (?, ?, ?, 'Pending')
        """, (res['room_id'], emp_id, datetime.now().strftime('%Y-%m-%d')))
        
        conn.commit()
        conn.close()
        return jsonify({"message": "Checked out successfully. Room put to housekeeping maintenance."})
    except Exception as e:
        return jsonify({"error": str(e)}), 500

# GET /api/housekeeping - Get all logs
@app.route('/api/housekeeping', methods=['GET'])
def get_housekeeping_logs():
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT hl.*, r.room_number, r.type as room_type, e.name as employee_name
        FROM HousekeepingLogs hl
        JOIN Rooms r ON hl.room_id = r.room_id
        JOIN Employees e ON hl.employee_id = e.employee_id
        ORDER BY hl.status DESC, hl.service_date DESC
    """)
    logs = cursor.fetchall()
    conn.close()
    return jsonify(logs)

# POST /api/housekeeping/<id>/complete - Mark cleaning complete
@app.route('/api/housekeeping/<int:log_id>/complete', methods=['POST'])
def complete_cleaning(log_id):
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        
        cursor.execute("SELECT room_id, status FROM HousekeepingLogs WHERE log_id = ?", (log_id,))
        log = cursor.fetchone()
        if not log:
            return jsonify({"error": "Housekeeping log not found"}), 404
            
        if log['status'] == 'Cleaned':
            return jsonify({"message": "Already cleaned"})
            
        cursor.execute("UPDATE HousekeepingLogs SET status = 'Cleaned' WHERE log_id = ?", (log_id,))
        cursor.execute("UPDATE Rooms SET status = 'Available' WHERE room_id = ?", (log['room_id'],))
        
        conn.commit()
        conn.close()
        return jsonify({"message": "Cleaning complete. Room is now available."})
    except Exception as e:
        return jsonify({"error": str(e)}), 500

if __name__ == '__main__':
    # Initialize the database file if it does not exist
    if not os.path.exists(DATABASE):
        init_db()
    app.run(debug=True, port=5000)
