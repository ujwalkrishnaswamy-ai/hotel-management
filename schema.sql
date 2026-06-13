-- Hotel Booking System Database Schema (SQLite)

-- Enable Foreign Key constraints
PRAGMA foreign_keys = ON;

-- 1. GUESTS TABLE
CREATE TABLE IF NOT EXISTS Guests (
    guest_id INTEGER PRIMARY KEY AUTOINCREMENT,
    name VARCHAR(100) NOT NULL,
    contact VARCHAR(20) UNIQUE NOT NULL,
    id_proof VARCHAR(100) NOT NULL,
    is_repeat_guest BOOLEAN DEFAULT 0
);

-- 2. ROOMS TABLE
CREATE TABLE IF NOT EXISTS Rooms (
    room_id INTEGER PRIMARY KEY AUTOINCREMENT,
    room_number VARCHAR(10) UNIQUE NOT NULL,
    type VARCHAR(50) NOT NULL CHECK(type IN ('Standard', 'Deluxe', 'Suite')),
    price_per_night DECIMAL(10, 2) NOT NULL,
    status VARCHAR(20) NOT NULL CHECK(status IN ('Available', 'Occupied', 'Maintenance')) DEFAULT 'Available'
);

-- 3. EMPLOYEES TABLE
CREATE TABLE IF NOT EXISTS Employees (
    employee_id INTEGER PRIMARY KEY AUTOINCREMENT,
    name VARCHAR(100) NOT NULL,
    role VARCHAR(50) NOT NULL CHECK(role IN ('Receptionist', 'Housekeeping', 'Manager')),
    contact VARCHAR(20) NOT NULL
);

-- 4. RESERVATIONS TABLE
CREATE TABLE IF NOT EXISTS Reservations (
    reservation_id INTEGER PRIMARY KEY AUTOINCREMENT,
    guest_id INTEGER NOT NULL,
    room_id INTEGER NOT NULL,
    check_in_date DATE NOT NULL,
    check_out_date DATE NOT NULL,
    status VARCHAR(20) NOT NULL CHECK(status IN ('Pending', 'Confirmed', 'CheckedIn', 'CheckedOut', 'Cancelled')) DEFAULT 'Confirmed',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (guest_id) REFERENCES Guests(guest_id) ON DELETE CASCADE,
    FOREIGN KEY (room_id) REFERENCES Rooms(room_id) ON DELETE CASCADE
);

-- 5. PAYMENTS TABLE
CREATE TABLE IF NOT EXISTS Payments (
    payment_id INTEGER PRIMARY KEY AUTOINCREMENT,
    reservation_id INTEGER NOT NULL,
    amount DECIMAL(10, 2) NOT NULL,
    payment_date DATE NOT NULL,
    payment_method VARCHAR(50) NOT NULL CHECK(payment_method IN ('Credit Card', 'Debit Card', 'Cash', 'UPI', 'Net Banking')),
    status VARCHAR(20) NOT NULL CHECK(status IN ('Paid', 'Refunded', 'Cancelled')) DEFAULT 'Paid',
    FOREIGN KEY (reservation_id) REFERENCES Reservations(reservation_id) ON DELETE CASCADE
);

-- 6. ADDITIONAL SERVICES TABLE (Add-ons)
CREATE TABLE IF NOT EXISTS AdditionalServices (
    service_id INTEGER PRIMARY KEY AUTOINCREMENT,
    name VARCHAR(100) UNIQUE NOT NULL,
    price DECIMAL(10, 2) NOT NULL
);

-- 7. RESERVATION SERVICES TABLE (Many-to-Many Join Table)
CREATE TABLE IF NOT EXISTS ReservationServices (
    reservation_id INTEGER NOT NULL,
    service_id INTEGER NOT NULL,
    quantity INTEGER NOT NULL DEFAULT 1 CHECK(quantity > 0),
    service_date DATE NOT NULL,
    PRIMARY KEY (reservation_id, service_id, service_date),
    FOREIGN KEY (reservation_id) REFERENCES Reservations(reservation_id) ON DELETE CASCADE,
    FOREIGN KEY (service_id) REFERENCES AdditionalServices(service_id) ON DELETE CASCADE
);

-- 8. HOUSEKEEPING LOGS TABLE (Operations)
CREATE TABLE IF NOT EXISTS HousekeepingLogs (
    log_id INTEGER PRIMARY KEY AUTOINCREMENT,
    room_id INTEGER NOT NULL,
    employee_id INTEGER NOT NULL,
    service_date DATE NOT NULL,
    status VARCHAR(20) NOT NULL CHECK(status IN ('Cleaned', 'Pending')) DEFAULT 'Pending',
    FOREIGN KEY (room_id) REFERENCES Rooms(room_id) ON DELETE CASCADE,
    FOREIGN KEY (employee_id) REFERENCES Employees(employee_id) ON DELETE CASCADE
);

-- CREATE INDEXES FOR FREQUENTLY QUERIED COLUMNS
CREATE INDEX IF NOT EXISTS idx_guest_contact ON Guests(contact);
CREATE INDEX IF NOT EXISTS idx_room_status ON Rooms(status);
CREATE INDEX IF NOT EXISTS idx_reservation_dates ON Reservations(check_in_date, check_out_date);
CREATE INDEX IF NOT EXISTS idx_payment_reservation ON Payments(reservation_id);

-- SEED REALISTIC SAMPLE DATA
-- Seeding Guests
INSERT OR IGNORE INTO Guests (guest_id, name, contact, id_proof, is_repeat_guest) VALUES
(1, 'John Doe', '9876543210', 'Passport: AA1234567', 1),
(2, 'Jane Smith', '8765432109', 'DL: XY98765', 0),
(3, 'Alice Johnson', '7654321098', 'Passport: BB9876543', 1),
(4, 'Bob Brown', '6543210987', 'VoterID: 12345', 0),
(5, 'Charlie Davis', '5432109876', 'DL: ZY65432', 0);

-- Seeding Rooms
INSERT OR IGNORE INTO Rooms (room_id, room_number, type, price_per_night, status) VALUES
(1, '101', 'Standard', 100.00, 'Occupied'),
(2, '102', 'Standard', 100.00, 'Available'),
(3, '201', 'Deluxe', 180.00, 'Occupied'),
(4, '202', 'Deluxe', 180.00, 'Available'),
(5, '301', 'Suite', 350.00, 'Occupied'),
(6, '302', 'Suite', 350.00, 'Maintenance');

-- Seeding Employees
INSERT OR IGNORE INTO Employees (employee_id, name, role, contact) VALUES
(1, 'David Miller', 'Receptionist', '9998887776'),
(2, 'Sarah Wilson', 'Housekeeping', '9998887775'),
(3, 'James Anderson', 'Housekeeping', '9998887774'),
(4, 'Emily Taylor', 'Manager', '9998887773'),
(5, 'Michael Thomas', 'Housekeeping', '9998887772');

-- Seeding Additional Services
INSERT OR IGNORE INTO AdditionalServices (service_id, name, price) VALUES
(1, 'Buffet Breakfast', 25.00),
(2, 'Airport Cab Pickup', 50.00),
(3, 'Luxury Spa Treatment', 80.00),
(4, 'Express Laundry', 15.00);

-- Seeding Reservations
-- (Assuming today is 2026-06-06)
INSERT OR IGNORE INTO Reservations (reservation_id, guest_id, room_id, check_in_date, check_out_date, status) VALUES
(1, 1, 1, '2026-06-01', '2026-06-05', 'CheckedOut'),
(2, 2, 3, '2026-06-05', '2026-06-09', 'CheckedIn'),
(3, 3, 5, '2026-06-06', '2026-06-12', 'CheckedIn'),
(4, 4, 2, '2026-06-08', '2026-06-12', 'Confirmed'),
(5, 5, 4, '2026-06-02', '2026-06-04', 'Cancelled');

-- Seeding Payments
INSERT OR IGNORE INTO Payments (payment_id, reservation_id, amount, payment_date, payment_method, status) VALUES
(1, 1, 440.00, '2026-06-01', 'Credit Card', 'Paid'), -- 4 nights * 100 + services (Breakfast qty 1, Laundry qty 1? Let's check below)
(2, 2, 720.00, '2026-06-05', 'UPI', 'Paid'),         -- 4 nights * 180
(3, 3, 2180.00, '2026-06-06', 'Debit Card', 'Paid'),  -- 6 nights * 350 + Spa
(4, 5, 180.00, '2026-06-02', 'Credit Card', 'Paid');   -- Cancellation fee (50% of room booking rate)

-- Seeding Reservation Services
INSERT OR IGNORE INTO ReservationServices (reservation_id, service_id, quantity, service_date) VALUES
(1, 1, 1, '2026-06-02'), -- John Doe Buffet Breakfast
(1, 4, 1, '2026-06-03'), -- John Doe Express Laundry
(2, 2, 1, '2026-06-05'), -- Jane Smith Cab
(3, 3, 1, '2026-06-07'); -- Alice Johnson Spa

-- Seeding Housekeeping Logs
INSERT OR IGNORE INTO HousekeepingLogs (log_id, room_id, employee_id, service_date, status) VALUES
(1, 1, 2, '2026-06-05', 'Cleaned'),
(2, 3, 3, '2026-06-05', 'Cleaned'),
(3, 5, 2, '2026-06-06', 'Cleaned'),
(4, 6, 5, '2026-06-06', 'Pending');  