import streamlit as st
import pandas as pd
import psycopg2
from psycopg2.extras import RealDictCursor
import bcrypt
from datetime import datetime, timedelta
import io
from fpdf import FPDF  # For PDF export
import os

# --------------------------
# Database Connection
# --------------------------
def get_db_connection():
    return psycopg2.connect(
        host=os.getenv("DB_HOST", "localhost"),
        port=os.getenv("DB_PORT", "5432"),
        dbname=os.getenv("DB_NAME", "leave_tracker"),
        user=os.getenv("DB_USER", "john-paul"),
        password=os.getenv("DB_PASSWORD", "qwer1234")
    )

# --------------------------
# Helper Functions
# --------------------------

def hash_password(password):
    return bcrypt.hashpw(password.encode('utf-8'), bcrypt.gensalt()).decode('utf-8')

def verify_password(plain_password, hashed_password):
    return bcrypt.checkpw(plain_password.encode('utf-8'), hashed_password.encode('utf-8'))

def load_employees():
    conn = get_db_connection()
    cur = conn.cursor(cursor_factory=RealDictCursor)
    cur.execute("SELECT * FROM employees;")
    data = cur.fetchall()
    cur.close()
    conn.close()
    return pd.DataFrame(data)

def load_leave_requests():
    conn = get_db_connection()
    cur = conn.cursor(cursor_factory=RealDictCursor)
    cur.execute("SELECT * FROM leave_requests ORDER BY submitted_at DESC;")
    data = cur.fetchall()
    cur.close()
    conn.close()
    # Always return DataFrame with expected columns
    columns = ['request_id', 'employee_id', 'start_date', 'end_date', 'status', 'submitted_at']
    if not data:
        return pd.DataFrame(columns=columns)
    return pd.DataFrame(data, columns=columns)

def add_employee(name, email, password, role, annual_days):
    conn = get_db_connection()
    cur = conn.cursor()
    hashed = hash_password(password)
    try:
        cur.execute("""
            INSERT INTO employees (name, email, password, role, annual_leave_days, used_leave_days)
            VALUES (%s, %s, %s, %s, %s, %s)
        """, (name, email, hashed, role, annual_days, 0))
        conn.commit()
    except psycopg2.IntegrityError:
        conn.rollback()
        return False
    finally:
        cur.close()
        conn.close()
    return True

def submit_leave_request(emp_id, start_date, end_date):
    duration = (end_date - start_date).days + 1
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("SELECT annual_leave_days, used_leave_days FROM employees WHERE employee_id = %s;", (int(emp_id),))
    row = cur.fetchone()
    if not row:
        cur.close()
        conn.close()
        return False, "Employee not found"
    total, used = row
    if duration > (total - used):
        cur.close()
        conn.close()
        return False, "Insufficient leave balance"
    cur.execute("""
        INSERT INTO leave_requests (employee_id, start_date, end_date, status, submitted_at)
        VALUES (%s, %s, %s, %s, %s)
    """, (int(emp_id), start_date, end_date, 'Pending', datetime.now()))
    conn.commit()
    cur.close()
    conn.close()
    return True, "Request submitted"

def update_leave_status(request_id, status):
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("SELECT employee_id, start_date, end_date FROM leave_requests WHERE request_id = %s;", (request_id,))
    req = cur.fetchone()
    if not req:
        cur.close()
        conn.close()
        return False
    emp_id, start, end = req
    duration = (end - start).days + 1
    if status == 'Approved':
        cur.execute("""
            UPDATE employees SET used_leave_days = used_leave_days + %s WHERE employee_id = %s
        """, (duration, int(emp_id)))
    cur.execute("UPDATE leave_requests SET status = %s WHERE request_id = %s", (status, request_id))
    conn.commit()
    cur.close()
    conn.close()
    return True

def export_to_csv(df, filename="data.csv"):
    return df.to_csv(index=False).encode('utf-8')

def export_to_pdf(df, title="Report"):
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Arial", 'B', 16)
    pdf.cell(0, 10, title, ln=True, align='C')
    pdf.ln(10)
    pdf.set_font("Arial", size=10)
    for i, row in df.iterrows():
        for col in df.columns:
            pdf.cell(40, 10, str(row[col]), border=1)
        pdf.ln(10)
    return pdf.output(dest='S').encode('latin1')

# --------------------------
# Initialize DB (run once)
# --------------------------
def init_db():
    conn = get_db_connection()
    cur = conn.cursor()
    # Employees table
    cur.execute("""
        CREATE TABLE IF NOT EXISTS employees (
            employee_id SERIAL PRIMARY KEY,
            name VARCHAR(100),
            email VARCHAR(100) UNIQUE,
            password VARCHAR(255),
            role VARCHAR(20),
            annual_leave_days INT,
            used_leave_days INT DEFAULT 0
        );
    """)
    # Leave requests
    cur.execute("""
        CREATE TABLE IF NOT EXISTS leave_requests (
            request_id SERIAL PRIMARY KEY,
            employee_id INT REFERENCES employees(employee_id),
            start_date DATE,
            end_date DATE,
            status VARCHAR(20),
            submitted_at TIMESTAMP
        );
    """)
    # Admin user (default: admin@example.com / adminpass)
    cur.execute("SELECT * FROM employees WHERE email = 'admin@example.com';")
    if cur.fetchone() is None:
        hashed = hash_password("adminpass")
        cur.execute("""
            INSERT INTO employees (name, email, password, role, annual_leave_days, used_leave_days)
            VALUES ('Admin User', 'admin@example.com', %s, 'admin', 25, 0)
        """, (hashed,))
    conn.commit()
    cur.close()
    conn.close()

# --------------------------
# Streamlit UI
# --------------------------
st.set_page_config(page_title="Leave Tracker", layout="wide")
st.title("🏖️ Annual Leave Tracker")

# Initialize DB on first run
init_db()

# Data will be loaded after login to avoid errors

# Sidebar login
st.sidebar.header("Login")
email = st.sidebar.text_input("Email")
password = st.sidebar.text_input("Password", type="password")
login_button = st.sidebar.button("Login")

if 'logged_in' not in st.session_state:
    st.session_state.logged_in = False
    st.session_state.employee = None

if login_button:
    try:
        employees_df = load_employees()
        emp = employees_df[employees_df['email'] == email]
        if len(emp) > 0:
            emp = emp.iloc[0]
            if verify_password(password, emp['password']):
                st.session_state.logged_in = True
                st.session_state.employee = emp
                st.success(f"Logged in as {emp['name']}")
            else:
                st.sidebar.error("Invalid password")
        else:
            st.sidebar.error("Email not found")
    except Exception as e:
        st.sidebar.error(f"Database connection error: {e}")

if not st.session_state.logged_in:
    st.info("Please log in to continue.")
else:
    emp = st.session_state.employee
    st.sidebar.success(f"Logged in as {emp['name']} ({emp['role']})")
    
    
    # Load data for the dashboard
    try:
        employees_df = load_employees()
        leave_requests_df = load_leave_requests()
    except Exception as e:
        st.error(f"Could not connect to database: {e}")
        st.stop()
        
    if st.sidebar.button("Logout"):
        st.session_state.logged_in = False
        st.session_state.employee = None
        st.rerun()

    # --------------------------
    # Employee Dashboard
    # --------------------------
    if emp['role'] == 'employee':
        st.subheader(f"Welcome, {emp['name']}")

        total = emp['annual_leave_days']
        used = emp['used_leave_days']
        remaining = total - used
        st.metric("Leave Balance", f"{remaining} days", delta=f"Used: {used}")

        st.markdown("---")
        st.header("Request Leave")
        col1, col2 = st.columns(2)
        with col1:
            start_date = st.date_input("Start Date", datetime.now().date())
        with col2:
            end_date = st.date_input("End Date", datetime.now().date() + timedelta(days=1))

        if st.button("Submit Request"):
            if start_date > end_date:
                st.error("End date must be after start date.")
            elif start_date < datetime.now().date():
                st.error("Cannot request past dates.")
            else:
                success, msg = submit_leave_request(int(emp['employee_id']), start_date, end_date)
                if success:
                    st.success(msg)
                    st.rerun()
                else:
                    st.error(msg)

        st.markdown("---")
        st.header("Your Requests")
        if not leave_requests_df.empty and 'employee_id' in leave_requests_df.columns:
            my_reqs = leave_requests_df[leave_requests_df['employee_id'] == int(emp['employee_id'])].copy()
            if not my_reqs.empty:
                my_reqs['Duration'] = [(r['end_date'] - r['start_date']).days + 1 for _, r in my_reqs.iterrows()]
                st.dataframe(my_reqs[['request_id', 'start_date', 'end_date', 'Duration', 'status', 'submitted_at']])
            else:
                st.info("No requests found.")
        else:
            st.info("No requests found.")

    # --------------------------
    # Admin Dashboard
    # --------------------------
    elif emp['role'] == 'admin':
        st.subheader("👨‍💼 Admin Panel")

        # Register new employee
        st.header("➕ Register New Employee")
        with st.form("register_form"):
            name = st.text_input("Full Name")
            email = st.text_input("Email")
            pwd = st.text_input("Password", type="password")
            role = st.selectbox("Role", ["employee", "admin"])
            days = st.number_input("Annual Leave Days", min_value=1, value=20)
            submitted = st.form_submit_button("Register")
            if submitted:
                if add_employee(name, email, pwd, role, days):
                    st.success(f"Employee {name} added!")
                else:
                    st.error("Email already exists.")

        # Team summary
        st.header("👥 Team Leave Summary")
        team = employees_df.copy()
        team['Remaining'] = team['annual_leave_days'] - team['used_leave_days']
        st.dataframe(team[['name', 'email', 'annual_leave_days', 'used_leave_days', 'Remaining']])

        # Export buttons
        csv_data = export_to_csv(team)
        pdf_data = export_to_pdf(team, "Team Leave Report")
        col1, col2 = st.columns(2)
        with col1:
            st.download_button("📥 Export CSV", csv_data, "team_leave.csv", "text/csv")
        with col2:
            st.download_button("📥 Export PDF", pdf_data, "team_leave.pdf", "application/pdf")

        # Pending requests
        st.header("📬 Pending Requests")
        if not leave_requests_df.empty and 'status' in leave_requests_df.columns:
            pending = leave_requests_df[leave_requests_df['status'] == 'Pending']
        else:
            # Ensure columns exist for downstream code
            pending = pd.DataFrame(columns=['request_id', 'employee_id', 'start_date', 'end_date', 'status', 'submitted_at'])
        if not pending.empty:
            for _, req in pending.iterrows():
                emp_name = employees_df[employees_df['employee_id'] == int(req['employee_id'])]['name'].values[0]
                duration = (req['end_date'] - req['start_date']).days + 1
                with st.expander(f"{emp_name}: {req['start_date']} to {req['end_date']} ({duration} days)"):
                    col1, col2 = st.columns(2)
                    with col1:
                        if st.button("✅ Approve", key=f"app_{req['request_id']}"):
                            update_leave_status(req['request_id'], 'Approved')
                            st.success("Approved!")
                            st.rerun()
                    with col2:
                        if st.button("❌ Reject", key=f"rej_{req['request_id']}"):
                            update_leave_status(req['request_id'], 'Rejected')
                            st.success("Rejected!")
                            st.rerun()
        else:
            st.info("No pending requests.")

        # All requests
        st.header("📋 All Leave Requests")
        if not leave_requests_df.empty:
            st.dataframe(leave_requests_df)
            st.download_button("📥 Export All Requests (CSV)", export_to_csv(leave_requests_df), "all_requests.csv")
        else:
            st.info("No requests yet.")