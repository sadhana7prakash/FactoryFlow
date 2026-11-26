from flask import (
    Flask, render_template, request, redirect,
    url_for, flash, make_response, session
)
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from io import BytesIO, StringIO
from pathlib import Path
from functools import wraps
from werkzeug.security import generate_password_hash, check_password_hash
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas
import sqlite3
import csv

# --------------------------------------------------
# APPLICATION CONFIGURATION
# --------------------------------------------------
BASE_DIR = Path(__file__).resolve().parent

# Keep using the benchmark database. Do not delete your database.
DB_PATH = BASE_DIR / "factoryflow_benchmark.db"

app = Flask(__name__)
app.secret_key = "change-this-development-secret"


# --------------------------------------------------
# DATABASE AND ACCESS CONTROL
# --------------------------------------------------
def get_db():
    db = sqlite3.connect(DB_PATH)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    return db


def role_home(role):
    pages = {
        "salesman": "salesman_orders",
        "production": "production",
        "accountant": "reports",
        "owner": "owner_dashboard",
        "admin": "dashboard"
    }
    return redirect(url_for(pages.get(role, "login")))


def role_required(*allowed_roles):
    def decorator(function):
        @wraps(function)
        def wrapper(*args, **kwargs):
            if "user_id" not in session:
                return redirect(url_for("login"))

            # Check the account status on every protected request.
            # This immediately blocks a user whose account was deactivated.
            with get_db() as db:
                user = db.execute(
                    "SELECT is_active FROM users WHERE id=?",
                    (session["user_id"],)
                ).fetchone()

            if not user or not user["is_active"]:
                session.clear()
                flash("Your account is inactive. Please contact the administrator.", "error")
                return redirect(url_for("login"))

            if session.get("role") not in allowed_roles:
                flash("You do not have permission to access this page.", "error")
                return role_home(session.get("role"))

            return function(*args, **kwargs)

        return wrapper
    return decorator


# --------------------------------------------------
# AUDIT LOGGING
# --------------------------------------------------
def write_audit_log(db, action, entity_type, entity_id, details):
    """Record an important user-management or business action."""
    db.execute("""
        INSERT INTO audit_logs
        (user_id, username, action, entity_type, entity_id, details)
        VALUES (?, ?, ?, ?, ?, ?)
    """, (
        session.get("user_id"),
        session.get("username", "system"),
        action,
        entity_type,
        entity_id,
        details
    ))


# --------------------------------------------------
# LOGIN AND LOGOUT
# --------------------------------------------------
@app.route("/login", methods=["GET", "POST"])
def login():
    if session.get("user_id"):
        return role_home(session.get("role"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        with get_db() as db:
            user = db.execute(
                "SELECT * FROM users WHERE username=?",
                (username,)
            ).fetchone()

        if not user:
            flash("Invalid username or password.", "error")

        elif not check_password_hash(user["password_hash"], password):
            flash("Invalid username or password.", "error")

        elif not user["is_active"]:
            flash(
                "Your account is inactive. Contact the administrator.",
                "error"
            )

        else:
            session.clear()
            session["user_id"] = user["id"]
            session["username"] = user["username"]
            session["role"] = user["role"]
            return role_home(user["role"])

    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


# --------------------------------------------------
# DATABASE INITIALIZATION
# --------------------------------------------------
def init_db():
    with get_db() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS customers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            state TEXT NOT NULL,
            gstin TEXT
        );

        CREATE TABLE IF NOT EXISTS products (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE,
            pack_size TEXT NOT NULL,
            selling_price_paise INTEGER NOT NULL,
            gst_rate REAL NOT NULL DEFAULT 5
        );

        CREATE TABLE IF NOT EXISTS materials (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE,
            unit TEXT NOT NULL,
            opening_qty REAL NOT NULL DEFAULT 0,
            standard_cost_paise INTEGER NOT NULL DEFAULT 0
        );

        CREATE TABLE IF NOT EXISTS bom_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            product_id INTEGER NOT NULL REFERENCES products(id),
            material_id INTEGER NOT NULL REFERENCES materials(id),
            standard_qty REAL NOT NULL,
            expected_packets INTEGER NOT NULL,
            UNIQUE(product_id, material_id)
        );

        CREATE TABLE IF NOT EXISTS stock_movements (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            material_id INTEGER REFERENCES materials(id),
            product_id INTEGER REFERENCES products(id),
            movement_type TEXT NOT NULL,
            quantity REAL NOT NULL,
            unit_cost_paise INTEGER,
            reference TEXT NOT NULL,
            note TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS production_runs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            product_id INTEGER NOT NULL REFERENCES products(id),
            planned_packets INTEGER NOT NULL,
            actual_good_packets INTEGER NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS production_consumption (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            run_id INTEGER NOT NULL REFERENCES production_runs(id),
            material_id INTEGER NOT NULL REFERENCES materials(id),
            planned_qty REAL NOT NULL,
            actual_qty REAL NOT NULL,
            damaged_qty REAL NOT NULL DEFAULT 0
        );

        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL,
            is_active INTEGER NOT NULL DEFAULT 1
        );
        CREATE TABLE IF NOT EXISTS audit_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER REFERENCES users(id),
            action TEXT NOT NULL,
            entity_type TEXT,
            entity_id INTEGER,
            details TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            customer_id INTEGER NOT NULL REFERENCES customers(id),
            product_id INTEGER NOT NULL REFERENCES products(id),
            quantity INTEGER NOT NULL,
            status TEXT NOT NULL DEFAULT 'Pending',
            salesman_id INTEGER REFERENCES users(id),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS payments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            order_id INTEGER NOT NULL REFERENCES orders(id),
            amount_paise INTEGER NOT NULL,
            paid_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS invoices (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            order_id INTEGER NOT NULL UNIQUE REFERENCES orders(id),
            invoice_number TEXT NOT NULL UNIQUE,
            invoice_date TEXT NOT NULL,
            taxable_paise INTEGER NOT NULL,
            cgst_paise INTEGER NOT NULL DEFAULT 0,
            sgst_paise INTEGER NOT NULL DEFAULT 0,
            igst_paise INTEGER NOT NULL DEFAULT 0,
            total_paise INTEGER NOT NULL
        );

        CREATE TABLE IF NOT EXISTS production_costs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            run_id INTEGER NOT NULL UNIQUE REFERENCES production_runs(id),
            material_cost_paise INTEGER NOT NULL,
            labour_paise INTEGER NOT NULL,
            power_gas_paise INTEGER NOT NULL,
            total_cost_paise INTEGER NOT NULL,
            cost_per_packet_paise INTEGER NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS audit_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER REFERENCES users(id),
            username TEXT NOT NULL,
            action TEXT NOT NULL,
            entity_type TEXT NOT NULL,
            entity_id INTEGER,
            details TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        """)

        # Add columns safely when opening an older version of the database.
        migrations = {
            "orders": {
                "salesman_id": "INTEGER REFERENCES users(id)"
            },
            "stock_movements": {
                "unit_cost_paise": "INTEGER"
            },
            "production_consumption": {
                "damaged_qty": "REAL NOT NULL DEFAULT 0"
            },
            "materials": {
                "standard_cost_paise": "INTEGER NOT NULL DEFAULT 0"
            },
            "users": {
                "is_active": "INTEGER NOT NULL DEFAULT 1"
            }
        }

        for table, columns in migrations.items():
            existing = {
                row["name"]
                for row in db.execute(f"PRAGMA table_info({table})")
            }

            for column, definition in columns.items():
                if column not in existing:
                    db.execute(
                        f"ALTER TABLE {table} ADD COLUMN {column} {definition}"
                    )

        # Create demo accounts only if they do not already exist.
        demo_users = [
            ("salesman", "sales123", "salesman"),
            ("admin", "admin123", "admin"),
            ("production", "prod123", "production"),
            ("accountant", "account123", "accountant"),
            ("owner", "owner123", "owner")
        ]

        for username, password, role in demo_users:
            exists = db.execute(
                "SELECT id FROM users WHERE username=?",
                (username,)
            ).fetchone()

            if not exists:
                db.execute("""
                    INSERT INTO users(username, password_hash, role)
                    VALUES (?, ?, ?)
                """, (
                    username,
                    generate_password_hash(password),
                    role
                ))

        # Seed the benchmark data only when no product exists.
        if db.execute("SELECT COUNT(*) FROM products").fetchone()[0] == 0:
            db.execute("""
                INSERT INTO products
                (name, pack_size, selling_price_paise, gst_rate)
                VALUES ('Murukku', '200g', 5000, 5)
            """)

            db.executemany("""
                INSERT INTO customers(name, state, gstin)
                VALUES (?, ?, ?)
            """, [
                ("Retailer A", "Tamil Nadu", "DEMO-GSTIN-TN"),
                ("Distributor B", "Karnataka", "DEMO-GSTIN-KA")
            ])

            db.executemany("""
                INSERT INTO materials
                (name, unit, opening_qty, standard_cost_paise)
                VALUES (?, ?, ?, ?)
            """, [
                ("Flour", "kg", 100, 4200),
                ("Cooking oil", "L", 30, 14000),
                ("Spice mix", "kg", 5, 20000),
                ("200g pouch", "pieces", 500, 250),
                ("Carton", "pieces", 30, 1500)
            ])

            materials = {
                row["name"]: row["id"]
                for row in db.execute("SELECT id, name FROM materials")
            }

            product_id = db.execute(
                "SELECT id FROM products WHERE name='Murukku'"
            ).fetchone()["id"]

            db.executemany("""
                INSERT INTO bom_items
                (product_id, material_id, standard_qty, expected_packets)
                VALUES (?, ?, ?, ?)
            """, [
                (product_id, materials["Flour"], 40, 200),
                (product_id, materials["Cooking oil"], 10, 200),
                (product_id, materials["Spice mix"], 1.2, 200),
                (product_id, materials["200g pouch"], 200, 200),
                (product_id, materials["Carton"], 10, 200)
            ])

            db.execute("""
                INSERT INTO stock_movements
                (product_id, movement_type, quantity, reference, note)
                VALUES (?, 'OPENING', 50, 'OPENING-STOCK',
                        'Opening finished-goods stock')
            """, (product_id,))

        # Fill missing standard costs without overwriting existing costs.
        db.execute("""
            UPDATE materials
            SET standard_cost_paise = CASE name
                WHEN 'Flour' THEN 4200
                WHEN 'Cooking oil' THEN 14000
                WHEN 'Spice mix' THEN 20000
                WHEN '200g pouch' THEN 250
                WHEN 'Carton' THEN 1500
                ELSE standard_cost_paise
            END
            WHERE standard_cost_paise = 0
        """)

# --------------------------------------------------
# AUDIT LOGGING
# --------------------------------------------------

def write_audit_log(
    db,
    action,
    entity_type=None,
    entity_id=None,
    details=""
):
    user_id = session.get("user_id")

    # Get the logged-in user's username
    user = None

    if user_id:
        user = db.execute(
            "SELECT username FROM users WHERE id = ?",
            (user_id,)
        ).fetchone()

    username = user["username"] if user else "system"

    # Save the activity in the audit log
    db.execute("""
        INSERT INTO audit_logs
        (user_id, username, action, entity_type, entity_id, details)
        VALUES (?, ?, ?, ?, ?, ?)
    """, (
        user_id,
        username,
        action,
        entity_type,
        entity_id,
        details
    ))
# --------------------------------------------------
# STOCK BALANCE HELPERS
# --------------------------------------------------
def material_balance(db, material_id):
    row = db.execute("""
        SELECT m.opening_qty + COALESCE(SUM(
            CASE
                WHEN sm.movement_type IN ('PURCHASE', 'RETURN_IN')
                    THEN sm.quantity
                WHEN sm.movement_type IN ('ISSUE', 'DAMAGE', 'ADJUST_OUT')
                    THEN -sm.quantity
                ELSE 0
            END
        ), 0) AS balance
        FROM materials m
        LEFT JOIN stock_movements sm ON sm.material_id = m.id
        WHERE m.id = ?
        GROUP BY m.id
    """, (material_id,)).fetchone()

    return row["balance"] if row else 0


def finished_balance(db, product_id):
    row = db.execute("""
        SELECT COALESCE(SUM(
            CASE
                WHEN movement_type IN ('OPENING', 'PRODUCTION_IN', 'RETURN_IN')
                    THEN quantity
                WHEN movement_type IN ('DISPATCH', 'DAMAGE', 'ADJUST_OUT')
                    THEN -quantity
                ELSE 0
            END
        ), 0) AS balance
        FROM stock_movements
        WHERE product_id = ?
    """, (product_id,)).fetchone()

    return row["balance"]


def money(paise):
    value = Decimal(str(paise or 0)) / Decimal("100")
    return f"₹{value:,.2f}"


def financial_year(today):
    if today.month >= 4:
        return f"{today.year}-{str(today.year + 1)[-2:]}"
    return f"{today.year - 1}-{str(today.year)[-2:]}"


# --------------------------------------------------
# SALESMAN
# --------------------------------------------------
@app.route("/salesman")
@role_required("salesman")
def salesman_orders():
    with get_db() as db:
        customers = db.execute(
            "SELECT * FROM customers ORDER BY name"
        ).fetchall()

        products = db.execute(
            "SELECT * FROM products ORDER BY name"
        ).fetchall()

        orders = db.execute("""
            SELECT o.*, c.name AS customer, p.name AS product
            FROM orders o
            JOIN customers c ON c.id = o.customer_id
            JOIN products p ON p.id = o.product_id
            WHERE o.salesman_id = ?
            ORDER BY o.id DESC
        """, (session["user_id"],)).fetchall()

    return render_template(
        "salesman.html",
        customers=customers,
        products=products,
        orders=orders
    )


# --------------------------------------------------
# ADMIN / PRODUCTION DASHBOARD
# --------------------------------------------------
@app.route("/")
@role_required("admin", "production", "owner")
def dashboard():
    with get_db() as db:
        products = db.execute(
            "SELECT * FROM products ORDER BY name"
        ).fetchall()

        materials = db.execute(
            "SELECT * FROM materials ORDER BY name"
        ).fetchall()

        stock_rows = [
            {
                "id": m["id"],
                "name": m["name"],
                "unit": m["unit"],
                "balance": material_balance(db, m["id"])
            }
            for m in materials
        ]

        finished_rows = [
            {
                "name": p["name"],
                "pack_size": p["pack_size"],
                "balance": finished_balance(db, p["id"])
            }
            for p in products
        ]

        orders = db.execute("""
            SELECT o.id, c.name AS customer, p.name AS product,
                   p.pack_size, o.quantity, o.status, o.created_at,
                   COALESCE(
                       (SELECT total_paise FROM invoices
                        WHERE order_id = o.id), 0
                   ) AS invoice_total_paise,
                   COALESCE(
                       (SELECT SUM(amount_paise) FROM payments
                        WHERE order_id = o.id), 0
                   ) AS paid_paise
            FROM orders o
            JOIN customers c ON c.id = o.customer_id
            JOIN products p ON p.id = o.product_id
            ORDER BY o.id DESC LIMIT 10
        """).fetchall()

    return render_template(
        "index.html",
        stock_rows=stock_rows,
        finished_rows=finished_rows,
        orders=orders
    )


# --------------------------------------------------
# PURCHASE
# --------------------------------------------------
@app.route("/purchase", methods=["POST"])
@role_required("admin", "production")
def purchase():
    material_id = request.form.get("material_id", type=int)
    quantity = request.form.get("quantity", type=float)

    try:
        unit_price = Decimal(request.form.get("unit_price", "0"))

        if not unit_price.is_finite():
            raise ValueError

        unit_cost_paise = int(
            (unit_price * 100).quantize(
                Decimal("1"), rounding=ROUND_HALF_UP
            )
        )

    except (InvalidOperation, ValueError):
        flash("Enter a valid purchase price.", "error")
        return role_home(session["role"])

    if not material_id or not quantity or quantity <= 0 or unit_price <= 0:
        flash("Enter valid purchase details.", "error")
        return role_home(session["role"])

    with get_db() as db:
        material = db.execute(
            "SELECT id, name FROM materials WHERE id=?",
            (material_id,)
        ).fetchone()

        if not material:
            flash("Material not found.", "error")
            return role_home(session["role"])

        reference = f"PURCHASE-{date.today():%Y%m%d}-{material_id}"

        db.execute("""
            INSERT INTO stock_movements
            (material_id, movement_type, quantity,
             unit_cost_paise, reference, note)
            VALUES (?, 'PURCHASE', ?, ?, ?, 'Material purchase')
        """, (
            material_id, quantity, unit_cost_paise, reference
        ))

        write_audit_log(
            db, "PURCHASE_RECORDED", "material", material_id,
            f"Purchased {quantity} {material['name']} at {money(unit_cost_paise)} per unit"
        )

    flash("Purchase recorded successfully.", "success")
    return role_home(session["role"])


# --------------------------------------------------
# PRODUCTION ENTRY
# --------------------------------------------------
@app.route("/production", methods=["GET", "POST"])
@role_required("admin", "production")
def production():
    if request.method == "GET":
        with get_db() as db:
            products = db.execute(
                "SELECT * FROM products ORDER BY name"
            ).fetchall()

            materials = db.execute(
                "SELECT * FROM materials ORDER BY name"
            ).fetchall()

            stock_rows = [
                {
                    "name": m["name"],
                    "unit": m["unit"],
                    "balance": material_balance(db, m["id"])
                }
                for m in materials
            ]

        return render_template(
            "production.html",
            products=products,
            materials=stock_rows
        )

    product_id = request.form.get("product_id", type=int)
    actual_output = request.form.get("actual_output", type=int)

    if not product_id or not actual_output or actual_output <= 0:
        flash("Enter a valid product and production output.", "error")
        return redirect(url_for("production"))

    form_fields = {
        "Flour": "flour_used",
        "Cooking oil": "oil_used",
        "Spice mix": "spice_used",
        "200g pouch": "pouches_used",
        "Carton": "cartons_used"
    }

    actual_quantities = {}

    try:
        for name, field in form_fields.items():
            value = Decimal(request.form.get(field, ""))

            if not value.is_finite() or value < 0:
                raise ValueError

            actual_quantities[name] = value

        damaged_pouches = int(request.form.get("damaged_pouches", ""))

        if damaged_pouches < 0:
            raise ValueError

    except (InvalidOperation, ValueError, TypeError):
        flash("Enter valid actual consumption quantities.", "error")
        return redirect(url_for("production"))

    if damaged_pouches > actual_quantities["200g pouch"]:
        flash("Damaged pouches cannot exceed total pouches consumed.", "error")
        return redirect(url_for("production"))

    if actual_quantities["200g pouch"] < actual_output + damaged_pouches:
        flash(
            "Pouches consumed must cover good packets and damaged pouches.",
            "error"
        )
        return redirect(url_for("production"))

    with get_db() as db:
        bom = db.execute("""
            SELECT b.material_id, b.standard_qty, b.expected_packets,
                   m.name, m.unit
            FROM bom_items b
            JOIN materials m ON m.id = b.material_id
            WHERE b.product_id = ?
        """, (product_id,)).fetchall()

        if not bom:
            flash("No BOM found for this product.", "error")
            return redirect(url_for("production"))

        planned_packets = bom[0]["expected_packets"]
        bom_names = {item["name"] for item in bom}

        if bom_names != set(form_fields):
            flash("BOM materials do not match the production form.", "error")
            return redirect(url_for("production"))

        for item in bom:
            actual = actual_quantities[item["name"]]
            available = Decimal(str(
                material_balance(db, item["material_id"])
            ))

            if actual > available:
                flash(
                    f"Insufficient {item['name']}: "
                    f"{available} available, {actual} required.",
                    "error"
                )
                return redirect(url_for("production"))

        cur = db.execute("""
            INSERT INTO production_runs
            (product_id, planned_packets, actual_good_packets)
            VALUES (?, ?, ?)
        """, (product_id, planned_packets, actual_output))

        run_id = cur.lastrowid
        reference = f"PRODUCTION-{run_id}"
        variance_messages = []

        for item in bom:
            name = item["name"]
            actual = actual_quantities[name]
            planned = Decimal(str(item["standard_qty"]))
            damaged = damaged_pouches if name == "200g pouch" else 0

            db.execute("""
                INSERT INTO production_consumption
                (run_id, material_id, planned_qty, actual_qty, damaged_qty)
                VALUES (?, ?, ?, ?, ?)
            """, (
                run_id,
                item["material_id"],
                float(planned),
                float(actual),
                damaged
            ))

            if actual > 0:
                db.execute("""
                    INSERT INTO stock_movements
                    (material_id, movement_type, quantity, reference, note)
                    VALUES (?, 'ISSUE', ?, ?, ?)
                """, (
                    item["material_id"],
                    float(actual),
                    reference,
                    f"Actual production consumption: {name}"
                ))

            if planned > 0:
                variance = ((actual - planned) / planned) * 100

                if abs(variance) > Decimal("0.001"):
                    status = (
                        "EXCEEDS 3% TOLERANCE"
                        if abs(variance) > 3
                        else "Within 3% tolerance"
                    )
                    variance_messages.append(
                        f"{name}: {variance:+.1f}% ({status})"
                    )

        db.execute("""
            INSERT INTO stock_movements
            (product_id, movement_type, quantity, reference, note)
            VALUES (?, 'PRODUCTION_IN', ?, ?, 'Good packets produced')
        """, (product_id, actual_output, reference))

        yield_variance = (
            (Decimal(actual_output) - Decimal(planned_packets))
            / Decimal(planned_packets)
        ) * 100

        write_audit_log(
            db, "PRODUCTION_RECORDED", "production_run", run_id,
            f"Produced {actual_output} good packets; planned {planned_packets}"
        )

    message = (
        f"Production run #{run_id} saved. "
        f"Yield variance: {yield_variance:+.1f}%."
    )

    if abs(yield_variance) > 3:
        message += " Yield variance exceeds 3% tolerance."

    if variance_messages:
        message += " Material variances: " + "; ".join(variance_messages)

    flash(message, "success")
    return redirect(url_for("production"))


# --------------------------------------------------
# SALES ORDERS
# --------------------------------------------------
@app.route("/order", methods=["POST"])
@role_required("admin", "salesman")
def create_order():
    customer_id = request.form.get("customer_id", type=int)
    product_id = request.form.get("product_id", type=int)
    quantity = request.form.get("quantity", type=int)

    if not customer_id or not product_id or not quantity or quantity <= 0:
        flash("Enter valid order details.", "error")
        return role_home(session["role"])

    with get_db() as db:
        customer = db.execute(
            "SELECT id FROM customers WHERE id=?", (customer_id,)
        ).fetchone()
        product = db.execute(
            "SELECT id FROM products WHERE id=?", (product_id,)
        ).fetchone()

        if not customer or not product:
            flash("Select a valid customer and product.", "error")
            return role_home(session["role"])

        cursor = db.execute("""
            INSERT INTO orders(customer_id, product_id, quantity, salesman_id)
            VALUES (?, ?, ?, ?)
        """, (
            customer_id, product_id, quantity, session["user_id"]
        ))

        write_audit_log(
            db, "ORDER_CREATED", "order", cursor.lastrowid,
            f"New order submitted for {quantity} units"
        )

    flash("Order submitted for administrator verification.", "success")
    return role_home(session["role"])


@app.route("/order/<int:order_id>/approve", methods=["POST"])
@role_required("admin")
def approve_order(order_id):
    with get_db() as db:
        order = db.execute(
            "SELECT * FROM orders WHERE id=?", (order_id,)
        ).fetchone()

        if not order:
            flash("Order not found.", "error")
            return redirect(url_for("dashboard"))

        if order["status"] != "Pending":
            flash("Only pending orders can be approved.", "error")
            return redirect(url_for("dashboard"))

        available = finished_balance(db, order["product_id"])

        if available < order["quantity"]:
            flash(
                f"Insufficient stock: {available:g} available, "
                f"{order['quantity']} requested.",
                "error"
            )
            return redirect(url_for("dashboard"))

        db.execute(
            "UPDATE orders SET status='Approved' WHERE id=?",
            (order_id,)
        )

        write_audit_log(
            db, "ORDER_APPROVED", "order", order_id,
            "Administrator approved the order"
        )

    flash("Order approved successfully.", "success")
    return redirect(url_for("dashboard"))


@app.route("/order/<int:order_id>/reject", methods=["POST"])
@role_required("admin")
def reject_order(order_id):
    with get_db() as db:
        order = db.execute(
            "SELECT * FROM orders WHERE id=?", (order_id,)
        ).fetchone()

        if not order:
            flash("Order not found.", "error")
            return redirect(url_for("dashboard"))

        if order["status"] != "Pending":
            flash("Only pending orders can be rejected.", "error")
            return redirect(url_for("dashboard"))

        db.execute(
            "UPDATE orders SET status='Rejected' WHERE id=?",
            (order_id,)
        )

        write_audit_log(
            db, "ORDER_REJECTED", "order", order_id,
            "Administrator rejected the order"
        )

    flash("Order rejected.", "success")
    return redirect(url_for("dashboard"))


@app.route("/order/<int:order_id>/dispatch", methods=["POST"])
@role_required("admin")
def dispatch_order(order_id):
    with get_db() as db:
        order = db.execute(
            "SELECT * FROM orders WHERE id=?", (order_id,)
        ).fetchone()

        if not order or order["status"] != "Approved":
            flash("Only approved orders can be dispatched.", "error")
            return redirect(url_for("dashboard"))

        available = finished_balance(db, order["product_id"])

        if available < order["quantity"]:
            flash("Not enough finished stock to dispatch this order.", "error")
            return redirect(url_for("dashboard"))

        db.execute("""
            INSERT INTO stock_movements
            (product_id, movement_type, quantity, reference, note)
            VALUES (?, 'DISPATCH', ?, ?, 'Order dispatch')
        """, (
            order["product_id"],
            order["quantity"],
            f"ORDER-{order_id}"
        ))

        db.execute(
            "UPDATE orders SET status='Dispatched' WHERE id=?",
            (order_id,)
        )

        write_audit_log(
            db, "ORDER_DISPATCHED", "order", order_id,
            f"Dispatched {order['quantity']} units"
        )

    flash("Order dispatched and finished-goods stock reduced.", "success")
    return redirect(url_for("dashboard"))


# --------------------------------------------------
# GST INVOICING
# --------------------------------------------------
@app.route("/order/<int:order_id>/invoice", methods=["POST"])
@role_required("admin")
def create_invoice(order_id):
    with get_db() as db:
        order = db.execute("""
            SELECT o.*, c.name AS customer, c.state, c.gstin,
                   p.name AS product, p.pack_size,
                   p.selling_price_paise, p.gst_rate
            FROM orders o
            JOIN customers c ON c.id = o.customer_id
            JOIN products p ON p.id = o.product_id
            WHERE o.id = ?
        """, (order_id,)).fetchone()

        if not order:
            flash("Order not found.", "error")
            return redirect(url_for("dashboard"))

        if order["status"] != "Approved":
            flash("Invoice can only be generated for approved orders.", "error")
            return redirect(url_for("dashboard"))

        existing = db.execute(
            "SELECT id FROM invoices WHERE order_id=?", (order_id,)
        ).fetchone()

        if existing:
            return redirect(url_for(
                "view_invoice", invoice_id=existing["id"]
            ))

        today = date.today()
        prefix = f"FF/{financial_year(today)}/"

        count = db.execute(
            "SELECT COUNT(*) FROM invoices WHERE invoice_number LIKE ?",
            (prefix + "%",)
        ).fetchone()[0]

        invoice_number = f"{prefix}{count + 1:04d}"
        taxable = order["quantity"] * order["selling_price_paise"]
        rate = Decimal(str(order["gst_rate"]))

        if order["state"].strip().casefold() == "tamil nadu":
            cgst = int(
                (Decimal(taxable) * rate / 200).quantize(
                    Decimal("1"), rounding=ROUND_HALF_UP
                )
            )
            sgst = cgst
            igst = 0
        else:
            cgst = sgst = 0
            igst = int(
                (Decimal(taxable) * rate / 100).quantize(
                    Decimal("1"), rounding=ROUND_HALF_UP
                )
            )

        total = taxable + cgst + sgst + igst

        cur = db.execute("""
            INSERT INTO invoices
            (order_id, invoice_number, invoice_date, taxable_paise,
             cgst_paise, sgst_paise, igst_paise, total_paise)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            order_id, invoice_number, today.isoformat(),
            taxable, cgst, sgst, igst, total
        ))

        invoice_id = cur.lastrowid

        write_audit_log(
            db, "INVOICE_CREATED", "invoice", invoice_id,
            f"Generated invoice {invoice_number}"
        )

    flash("GST invoice generated successfully.", "success")
    return redirect(url_for("view_invoice", invoice_id=invoice_id))


def get_invoice(invoice_id):
    with get_db() as db:
        return db.execute("""
            SELECT i.*, o.quantity, c.name AS customer,
                   c.state, c.gstin, p.name AS product,
                   p.pack_size, p.selling_price_paise
            FROM invoices i
            JOIN orders o ON o.id = i.order_id
            JOIN customers c ON c.id = o.customer_id
            JOIN products p ON p.id = o.product_id
            WHERE i.id = ?
        """, (invoice_id,)).fetchone()


@app.route("/invoice/<int:invoice_id>")
@role_required("admin", "accountant", "owner")
def view_invoice(invoice_id):
    invoice = get_invoice(invoice_id)

    if not invoice:
        flash("Invoice not found.", "error")
        return redirect(url_for("reports"))

    return render_template("invoice.html", invoice=invoice, money=money)


@app.route("/invoice/<int:invoice_id>/pdf")
@role_required("admin", "accountant", "owner")
def download_invoice(invoice_id):
    invoice = get_invoice(invoice_id)

    if not invoice:
        flash("Invoice not found.", "error")
        return redirect(url_for("reports"))

    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=A4)
    width, height = A4
    y = height - 60

    pdf.setFont("Helvetica-Bold", 20)
    pdf.drawString(50, y, "FACTORYFLOW")
    y -= 30

    pdf.setFont("Helvetica-Bold", 14)
    pdf.drawString(50, y, "GST TAX INVOICE")
    y -= 35

    pdf.setFont("Helvetica", 10)

    details = [
        f"Invoice Number: {invoice['invoice_number']}",
        f"Invoice Date: {invoice['invoice_date']}",
        "Supplier: FactoryFlow Demo Manufacturer",
        "Supplier Address: Tamil Nadu, India",
        "Supplier GSTIN: Not configured",
        f"Customer: {invoice['customer']}",
        f"Customer State: {invoice['state']}",
        f"Customer GSTIN: {invoice['gstin'] or 'Not provided'}",
        f"Product: {invoice['product']} ({invoice['pack_size']})",
        "HSN: Not configured",
        f"Quantity: {invoice['quantity']}",
        f"Unit Price: {money(invoice['selling_price_paise'])}",
        f"Taxable Amount: {money(invoice['taxable_paise'])}",
        f"CGST: {money(invoice['cgst_paise'])}",
        f"SGST: {money(invoice['sgst_paise'])}",
        f"IGST: {money(invoice['igst_paise'])}"
    ]

    for line in details:
        pdf.drawString(50, y, line)
        y -= 22

    y -= 10
    pdf.setFont("Helvetica-Bold", 14)
    pdf.drawString(
        50, y, f"Invoice Total: {money(invoice['total_paise'])}"
    )

    pdf.showPage()
    pdf.save()

    response = make_response(buffer.getvalue())
    response.headers["Content-Type"] = "application/pdf"
    response.headers["Content-Disposition"] = (
        "attachment; filename="
        f"{invoice['invoice_number'].replace('/', '-')}.pdf"
    )
    return response


@app.route("/order/<int:order_id>/invoice-link")
@role_required("admin", "accountant", "owner")
def order_invoice_link(order_id):
    with get_db() as db:
        invoice = db.execute(
            "SELECT id FROM invoices WHERE order_id=?", (order_id,)
        ).fetchone()

    if not invoice:
        flash("No invoice found for this order.", "error")
        return redirect(url_for("reports"))

    return redirect(url_for(
        "view_invoice", invoice_id=invoice["id"]
    ))


# --------------------------------------------------
# PAYMENTS
# --------------------------------------------------
@app.route("/order/<int:order_id>/payment", methods=["POST"])
@role_required("admin")
def record_payment(order_id):
    try:
        amount = Decimal(request.form.get("amount", "0"))

        if not amount.is_finite() or amount <= 0:
            raise ValueError

        amount_paise = int(
            (amount * 100).quantize(
                Decimal("1"), rounding=ROUND_HALF_UP
            )
        )

    except (InvalidOperation, ValueError):
        flash("Enter a valid payment amount.", "error")
        return redirect(url_for("dashboard"))

    with get_db() as db:
        invoice = db.execute("""
            SELECT total_paise FROM invoices WHERE order_id=?
        """, (order_id,)).fetchone()

        if not invoice:
            flash("Generate an invoice before recording payment.", "error")
            return redirect(url_for("dashboard"))

        paid = db.execute("""
            SELECT COALESCE(SUM(amount_paise), 0)
            FROM payments WHERE order_id=?
        """, (order_id,)).fetchone()[0]

        outstanding = invoice["total_paise"] - paid

        if amount_paise > outstanding:
            flash(
                f"Payment exceeds outstanding balance of {money(outstanding)}.",
                "error"
            )
            return redirect(url_for("dashboard"))

        db.execute("""
            INSERT INTO payments(order_id, amount_paise)
            VALUES (?, ?)
        """, (order_id, amount_paise))

        write_audit_log(
            db, "PAYMENT_RECORDED", "order", order_id,
            f"Payment received: {money(amount_paise)}"
        )

    flash("Payment recorded successfully.", "success")
    return redirect(url_for("dashboard"))


# --------------------------------------------------
# REPORTS
# --------------------------------------------------
def report_date_filter(column, start_date, end_date):
    """Build a safe date condition for a report query."""
    condition = ""
    params = []

    if start_date:
        condition += f" AND date({column}) >= date(?)"
        params.append(start_date)

    if end_date:
        condition += f" AND date({column}) <= date(?)"
        params.append(end_date)

    return condition, params


@app.route("/reports")
@role_required("admin", "accountant", "owner")
def reports():
    start_date = request.args.get("start_date", "").strip()
    end_date = request.args.get("end_date", "").strip()

    try:
        if start_date:
            date.fromisoformat(start_date)
        if end_date:
            date.fromisoformat(end_date)
        if start_date and end_date and start_date > end_date:
            raise ValueError
    except ValueError:
        flash("Please enter a valid date range.", "error")
        return redirect(url_for("reports"))

    with get_db() as db:
        # 1. Sales Register
        condition, params = report_date_filter(
            "i.invoice_date", start_date, end_date
        )
        sales = db.execute(f"""
            SELECT i.invoice_number, i.invoice_date,
                   c.name AS customer, c.state,
                   p.name AS product, o.quantity,
                   i.taxable_paise, i.cgst_paise,
                   i.sgst_paise, i.igst_paise, i.total_paise
            FROM invoices i
            JOIN orders o ON o.id = i.order_id
            JOIN customers c ON c.id = o.customer_id
            JOIN products p ON p.id = o.product_id
            WHERE 1=1 {condition}
            ORDER BY i.id DESC
        """, params).fetchall()

        # 2. Purchase Register
        condition, params = report_date_filter(
            "sm.created_at", start_date, end_date
        )
        purchases = db.execute(f"""
            SELECT sm.created_at, m.name AS material,
                   m.unit, sm.quantity, sm.unit_cost_paise,
                   sm.quantity * sm.unit_cost_paise AS total_paise,
                   sm.reference
            FROM stock_movements sm
            JOIN materials m ON m.id = sm.material_id
            WHERE sm.movement_type = 'PURCHASE' {condition}
            ORDER BY sm.id DESC
        """, params).fetchall()

        # 3. Stock Ledger
        condition, params = report_date_filter(
            "sm.created_at", start_date, end_date
        )
        stock_ledger = db.execute(f"""
            SELECT sm.created_at, m.name AS material,
                   p.name AS product, sm.movement_type,
                   sm.quantity, sm.reference, sm.note
            FROM stock_movements sm
            LEFT JOIN materials m ON m.id = sm.material_id
            LEFT JOIN products p ON p.id = sm.product_id
            WHERE 1=1 {condition}
            ORDER BY sm.id DESC
        """, params).fetchall()

        # 4. Production Variance
        condition, params = report_date_filter(
            "pr.created_at", start_date, end_date
        )
        production_rows = db.execute(f"""
            SELECT pr.id AS run_id, pr.created_at,
                   p.name AS product, pr.planned_packets,
                   pr.actual_good_packets,
                   pc.planned_qty, pc.actual_qty,
                   pc.damaged_qty, m.name AS material, m.unit
            FROM production_runs pr
            JOIN products p ON p.id = pr.product_id
            JOIN production_consumption pc ON pc.run_id = pr.id
            JOIN materials m ON m.id = pc.material_id
            WHERE 1=1 {condition}
            ORDER BY pr.id DESC, m.id
        """, params).fetchall()

        # 5. GST Summary
        condition, params = report_date_filter(
            "invoice_date", start_date, end_date
        )
        gst_summary = db.execute(f"""
            SELECT COUNT(*) AS invoice_count,
                   COALESCE(SUM(taxable_paise), 0) AS taxable,
                   COALESCE(SUM(cgst_paise), 0) AS cgst,
                   COALESCE(SUM(sgst_paise), 0) AS sgst,
                   COALESCE(SUM(igst_paise), 0) AS igst,
                   COALESCE(SUM(total_paise), 0) AS total
            FROM invoices
            WHERE 1=1 {condition}
        """, params).fetchone()

        # 6. Payments and Outstanding
        condition, params = report_date_filter(
            "i.invoice_date", start_date, end_date
        )
        collections = db.execute(f"""
            SELECT o.id AS order_id, c.name AS customer,
                   i.invoice_number, i.total_paise,
                   COALESCE(SUM(pay.amount_paise), 0) AS paid_paise,
                   i.total_paise -
                   COALESCE(SUM(pay.amount_paise), 0) AS outstanding_paise
            FROM invoices i
            JOIN orders o ON o.id = i.order_id
            JOIN customers c ON c.id = o.customer_id
            LEFT JOIN payments pay ON pay.order_id = o.id
            WHERE 1=1 {condition}
            GROUP BY i.id
            ORDER BY o.id DESC
        """, params).fetchall()

        # 7. Customer-wise Sales
        condition, params = report_date_filter(
            "i.invoice_date", start_date, end_date
        )
        customer_sales = db.execute(f"""
            SELECT c.name AS customer,
                   COUNT(DISTINCT i.id) AS invoice_count,
                   COALESCE(SUM(o.quantity), 0) AS total_quantity,
                   COALESCE(SUM(i.taxable_paise), 0) AS taxable_paise,
                   COALESCE(SUM(i.total_paise), 0) AS total_paise
            FROM invoices i
            JOIN orders o ON o.id = i.order_id
            JOIN customers c ON c.id = o.customer_id
            WHERE 1=1 {condition}
            GROUP BY c.id, c.name
            ORDER BY total_paise DESC
        """, params).fetchall()

        # 8. Product-wise Sales
        condition, params = report_date_filter(
            "i.invoice_date", start_date, end_date
        )
        product_sales = db.execute(f"""
            SELECT p.name AS product,
                   COUNT(DISTINCT i.id) AS invoice_count,
                   COALESCE(SUM(o.quantity), 0) AS total_quantity,
                   COALESCE(SUM(i.taxable_paise), 0) AS taxable_paise,
                   COALESCE(SUM(i.total_paise), 0) AS total_paise
            FROM invoices i
            JOIN orders o ON o.id = i.order_id
            JOIN products p ON p.id = o.product_id
            WHERE 1=1 {condition}
            GROUP BY p.id, p.name
            ORDER BY total_paise DESC
        """, params).fetchall()

        # 9. Outstanding Payment Ageing
        condition, params = report_date_filter(
            "i.invoice_date", start_date, end_date
        )
        outstanding_ageing = db.execute(f"""
            SELECT
                i.invoice_number,
                i.invoice_date,
                c.name AS customer,
                i.total_paise,
                COALESCE(SUM(pay.amount_paise), 0) AS paid_paise,
                i.total_paise -
                COALESCE(SUM(pay.amount_paise), 0) AS outstanding_paise,
                CAST(
                    julianday(date('now')) -
                    julianday(date(i.invoice_date))
                    AS INTEGER
                ) AS age_days,
                CASE
                    WHEN julianday(date('now')) -
                         julianday(date(i.invoice_date)) <= 30
                        THEN '0-30 days'
                    WHEN julianday(date('now')) -
                         julianday(date(i.invoice_date)) <= 60
                        THEN '31-60 days'
                    WHEN julianday(date('now')) -
                         julianday(date(i.invoice_date)) <= 90
                        THEN '61-90 days'
                    ELSE 'Above 90 days'
                END AS ageing_bucket
            FROM invoices i
            JOIN orders o ON o.id = i.order_id
            JOIN customers c ON c.id = o.customer_id
            LEFT JOIN payments pay ON pay.order_id = o.id
            WHERE 1=1 {condition}
            GROUP BY i.id
            HAVING i.total_paise -
                   COALESCE(SUM(pay.amount_paise), 0) > 0
            ORDER BY age_days DESC
        """, params).fetchall()

        ageing_summary = {
            "0-30 days": 0,
            "31-60 days": 0,
            "61-90 days": 0,
            "Above 90 days": 0
        }

        for row in outstanding_ageing:
            ageing_summary[row["ageing_bucket"]] += row["outstanding_paise"]

    return render_template(
        "reports.html",
        sales=sales,
        purchases=purchases,
        stock_ledger=stock_ledger,
        production_rows=production_rows,
        gst_summary=gst_summary,
        collections=collections,
        customer_sales=customer_sales,
        product_sales=product_sales,
        outstanding_ageing=outstanding_ageing,
        ageing_summary=ageing_summary,
        money=money,
        start_date=start_date,
        end_date=end_date
    )


@app.route("/reports/export/<report_type>")
@role_required("admin", "accountant", "owner")
def export_report(report_type):
    start_date = request.args.get("start_date", "").strip()
    end_date = request.args.get("end_date", "").strip()

    try:
        if start_date:
            date.fromisoformat(start_date)
        if end_date:
            date.fromisoformat(end_date)
        if start_date and end_date and start_date > end_date:
            raise ValueError
    except ValueError:
        flash("Invalid date range.", "error")
        return redirect(url_for("reports"))

    queries = {
        "sales": ("""
            SELECT i.invoice_number, i.invoice_date,
                   c.name AS customer, c.state,
                   p.name AS product, o.quantity,
                   i.taxable_paise, i.cgst_paise,
                   i.sgst_paise, i.igst_paise, i.total_paise
            FROM invoices i
            JOIN orders o ON o.id = i.order_id
            JOIN customers c ON c.id = o.customer_id
            JOIN products p ON p.id = o.product_id
            WHERE 1=1
        """, "i.invoice_date", "i.invoice_date"),

        "purchases": ("""
            SELECT sm.created_at, m.name AS material,
                   m.unit, sm.quantity, sm.unit_cost_paise,
                   sm.quantity * sm.unit_cost_paise AS total_paise,
                   sm.reference
            FROM stock_movements sm
            JOIN materials m ON m.id = sm.material_id
            WHERE sm.movement_type = 'PURCHASE'
        """, "sm.created_at", "sm.created_at"),

        "stock": ("""
            SELECT sm.created_at, m.name AS material,
                   p.name AS product, sm.movement_type,
                   sm.quantity, sm.reference, sm.note
            FROM stock_movements sm
            LEFT JOIN materials m ON m.id = sm.material_id
            LEFT JOIN products p ON p.id = sm.product_id
            WHERE 1=1
        """, "sm.created_at", "sm.created_at")
    }

    if report_type not in queries:
        flash("Invalid report type.", "error")
        return redirect(url_for("reports"))

    query, date_column, order_column = queries[report_type]
    params = []

    if start_date:
        query += f" AND date({date_column}) >= date(?)"
        params.append(start_date)

    if end_date:
        query += f" AND date({date_column}) <= date(?)"
        params.append(end_date)

    query += f" ORDER BY {order_column} DESC"

    with get_db() as db:
        rows = db.execute(query, params).fetchall()

    output = StringIO()
    writer = csv.writer(output)

    if rows:
        writer.writerow(rows[0].keys())
        writer.writerows([tuple(row) for row in rows])

    response = make_response(output.getvalue())
    response.headers["Content-Type"] = "text/csv; charset=utf-8"
    response.headers["Content-Disposition"] = (
        f"attachment; filename={report_type}_report.csv"
    )
    return response


# --------------------------------------------------
# PRODUCTION COSTING
# --------------------------------------------------
def material_average_cost(db, material_id):
    material = db.execute("""
        SELECT opening_qty, standard_cost_paise
        FROM materials WHERE id=?
    """, (material_id,)).fetchone()

    purchases = db.execute("""
        SELECT COALESCE(SUM(quantity), 0) AS qty,
               COALESCE(SUM(quantity * unit_cost_paise), 0) AS cost
        FROM stock_movements
        WHERE material_id=?
          AND movement_type='PURCHASE'
          AND unit_cost_paise IS NOT NULL
    """, (material_id,)).fetchone()

    opening_value = (
        Decimal(str(material["opening_qty"]))
        * Decimal(material["standard_cost_paise"])
    )

    total_qty = (
        Decimal(str(material["opening_qty"]))
        + Decimal(str(purchases["qty"]))
    )

    total_value = opening_value + Decimal(str(purchases["cost"]))
    return total_value / total_qty if total_qty > 0 else Decimal("0")


@app.route("/costing")
@role_required("admin", "owner", "production")
def costing():
    with get_db() as db:
        materials = db.execute(
            "SELECT * FROM materials ORDER BY name"
        ).fetchall()

        runs = db.execute("""
            SELECT pr.id, pr.created_at, p.name AS product,
                   pr.planned_packets, pr.actual_good_packets,
                   pc.total_cost_paise, pc.cost_per_packet_paise
            FROM production_runs pr
            JOIN products p ON p.id = pr.product_id
            LEFT JOIN production_costs pc ON pc.run_id = pr.id
            ORDER BY pr.id DESC
        """).fetchall()

    return render_template(
        "costing.html",
        materials=materials,
        runs=runs,
        money=money
    )


@app.route("/costing/material-cost", methods=["POST"])
@role_required("admin", "owner")
def update_material_cost():
    material_id = request.form.get("material_id", type=int)

    try:
        price = Decimal(request.form.get("standard_cost", ""))

        if not price.is_finite() or price < 0:
            raise ValueError

        cost_paise = int(
            (price * 100).quantize(
                Decimal("1"), rounding=ROUND_HALF_UP
            )
        )

    except (InvalidOperation, ValueError):
        flash("Enter a valid standard material cost.", "error")
        return redirect(url_for("costing"))

    with get_db() as db:
        material = db.execute(
            "SELECT id, name FROM materials WHERE id=?", (material_id,)
        ).fetchone()

        if not material:
            flash("Material not found.", "error")
            return redirect(url_for("costing"))

        db.execute("""
            UPDATE materials
            SET standard_cost_paise=?
            WHERE id=?
        """, (cost_paise, material_id))

        write_audit_log(
            db, "MATERIAL_COST_UPDATED", "material", material_id,
            f"Standard cost updated to {money(cost_paise)} per unit"
        )

    flash("Material standard cost updated.", "success")
    return redirect(url_for("costing"))


@app.route("/costing/<int:run_id>/calculate", methods=["POST"])
@role_required("admin", "owner")
def calculate_production_cost(run_id):
    try:
        labour = Decimal(request.form.get("labour", "0"))
        power_gas = Decimal(request.form.get("power_gas", "0"))

        if (
            not labour.is_finite()
            or not power_gas.is_finite()
            or labour < 0
            or power_gas < 0
        ):
            raise ValueError

        labour_paise = int(
            (labour * 100).quantize(
                Decimal("1"), rounding=ROUND_HALF_UP
            )
        )
        power_gas_paise = int(
            (power_gas * 100).quantize(
                Decimal("1"), rounding=ROUND_HALF_UP
            )
        )

    except (InvalidOperation, ValueError):
        flash("Enter valid labour and power/gas costs.", "error")
        return redirect(url_for("costing"))

    with get_db() as db:
        run = db.execute(
            "SELECT * FROM production_runs WHERE id=?", (run_id,)
        ).fetchone()

        if not run:
            flash("Production run not found.", "error")
            return redirect(url_for("costing"))

        consumption = db.execute("""
            SELECT pc.material_id, pc.actual_qty, m.name
            FROM production_consumption pc
            JOIN materials m ON m.id = pc.material_id
            WHERE pc.run_id=?
        """, (run_id,)).fetchall()

        material_cost = Decimal("0")
        missing_costs = []

        for item in consumption:
            quantity = Decimal(str(item["actual_qty"]))
            unit_cost = material_average_cost(db, item["material_id"])

            if quantity > 0 and unit_cost <= 0:
                missing_costs.append(item["name"])
            else:
                material_cost += quantity * unit_cost

        if missing_costs:
            flash(
                "Set a standard cost for these materials first: "
                + ", ".join(missing_costs),
                "error"
            )
            return redirect(url_for("costing"))

        material_cost_paise = int(
            material_cost.quantize(
                Decimal("1"), rounding=ROUND_HALF_UP
            )
        )

        total_cost = material_cost_paise + labour_paise + power_gas_paise
        good_packets = run["actual_good_packets"]

        if good_packets <= 0:
            flash("Production output must be greater than zero.", "error")
            return redirect(url_for("costing"))

        cost_per_packet = int(
            (Decimal(total_cost) / Decimal(good_packets)).quantize(
                Decimal("1"), rounding=ROUND_HALF_UP
            )
        )

        db.execute("""
            INSERT INTO production_costs
            (run_id, material_cost_paise, labour_paise,
             power_gas_paise, total_cost_paise, cost_per_packet_paise)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(run_id) DO UPDATE SET
                material_cost_paise=excluded.material_cost_paise,
                labour_paise=excluded.labour_paise,
                power_gas_paise=excluded.power_gas_paise,
                total_cost_paise=excluded.total_cost_paise,
                cost_per_packet_paise=excluded.cost_per_packet_paise
        """, (
            run_id, material_cost_paise, labour_paise,
            power_gas_paise, total_cost, cost_per_packet
        ))

        write_audit_log(
            db, "PRODUCTION_COST_CALCULATED", "production_run", run_id,
            f"Total production cost: {money(total_cost)}"
        )

    flash("Production costing calculated successfully.", "success")
    return redirect(url_for("costing"))


# --------------------------------------------------
# OWNER DASHBOARD
# --------------------------------------------------
@app.route("/owner")
@role_required("owner")
def owner_dashboard():
    with get_db() as db:
        sales = db.execute(
            "SELECT COALESCE(SUM(total_paise), 0) FROM invoices"
        ).fetchone()[0]

        payments = db.execute(
            "SELECT COALESCE(SUM(amount_paise), 0) FROM payments"
        ).fetchone()[0]

        outstanding = sales - payments

        order_stats = db.execute("""
            SELECT COUNT(*) AS total,
                   SUM(CASE WHEN status='Pending' THEN 1 ELSE 0 END) AS pending,
                   SUM(CASE WHEN status='Dispatched' THEN 1 ELSE 0 END) AS dispatched
            FROM orders
        """).fetchone()

        production_stats = db.execute("""
            SELECT COUNT(*) AS batches,
                   COALESCE(SUM(actual_good_packets), 0) AS output
            FROM production_runs
        """).fetchone()

        production_cost = db.execute("""
            SELECT COALESCE(SUM(total_cost_paise), 0)
            FROM production_costs
        """).fetchone()[0]

        stock_rows = db.execute(
            "SELECT id, name, unit FROM materials ORDER BY name"
        ).fetchall()

        stocks = [
            {
                "name": item["name"],
                "unit": item["unit"],
                "balance": material_balance(db, item["id"])
            }
            for item in stock_rows
        ]

        finished_rows = db.execute(
            "SELECT id, name FROM products"
        ).fetchall()

        finished_stock = [
            {
                "name": item["name"],
                "balance": finished_balance(db, item["id"])
            }
            for item in finished_rows
        ]

        recent_invoices = db.execute("""
            SELECT i.invoice_number, i.invoice_date,
                   c.name AS customer, i.total_paise
            FROM invoices i
            JOIN orders o ON o.id = i.order_id
            JOIN customers c ON c.id = o.customer_id
            ORDER BY i.id DESC LIMIT 5
        """).fetchall()

    return render_template(
        "owner.html",
        sales=sales,
        payments=payments,
        outstanding=outstanding,
        order_stats=order_stats,
        production_stats=production_stats,
        production_cost=production_cost,
        stocks=stocks,
        finished_stock=finished_stock,
        recent_invoices=recent_invoices,
        money=money
    )


# --------------------------------------------------
# USER MANAGEMENT
# --------------------------------------------------
@app.route("/users/create", methods=["POST"])
@role_required("admin")
def create_user():

    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    role = request.form.get("role", "").strip().lower()

    allowed_roles = [
        "salesman",
        "admin",
        "production",
        "accountant",
        "owner"
    ]

    # Step 1: Validate username
    if not username or len(username) < 3:
        flash("Username must contain at least 3 characters.", "error")
        return redirect(url_for("manage_users"))

    if len(username) > 50:
        flash("Username is too long.", "error")
        return redirect(url_for("manage_users"))

    # Step 2: Validate password
    if len(password) < 8:
        flash("Password must contain at least 8 characters.", "error")
        return redirect(url_for("manage_users"))

    # Step 3: Validate role
    if role not in allowed_roles:
        flash("Please select a valid user role.", "error")
        return redirect(url_for("manage_users"))

    with get_db() as db:

        # Step 4: Check whether username already exists
        existing_user = db.execute("""
            SELECT id, username, role, is_active
            FROM users
            WHERE username = ?
        """, (username,)).fetchone()

        if existing_user:
            flash(
                f"Username '{username}' already exists. "
                f"Role: {existing_user['role']}. "
                f"Status: {'Active' if existing_user['is_active'] else 'Inactive'}.",
                "error"
            )
            return redirect(url_for("manage_users"))

        # Step 5: Insert the new user
        try:
            cursor = db.execute("""
                INSERT INTO users
                (username, password_hash, role, is_active)
                VALUES (?, ?, ?, 1)
            """, (
                username,
                generate_password_hash(password),
                role
            ))

            new_user_id = cursor.lastrowid

        except sqlite3.IntegrityError as error:
            print("USER CREATION DATABASE ERROR:", error)
            flash(
                "Database rejected the new account. "
                "Check the VS Code terminal for the exact error.",
                "error"
            )
            return redirect(url_for("manage_users"))

        # Step 6: Record the action
        write_audit_log(
            db,
            "USER_CREATED",
            "user",
            new_user_id,
            f"Created {role} account: {username}"
        )

    flash("User account created successfully.", "success")
    return redirect(url_for("manage_users"))

@app.route("/users/<int:user_id>/toggle", methods=["POST"])
@role_required("admin")
def toggle_user(user_id):
    with get_db() as db:
        user = db.execute(
            "SELECT * FROM users WHERE id=?", (user_id,)
        ).fetchone()

        if not user:
            flash("User not found.", "error")
            return redirect(url_for("manage_users"))

        if user["id"] == session.get("user_id"):
            flash("You cannot deactivate your own account.", "error")
            return redirect(url_for("manage_users"))

        new_status = 0 if user["is_active"] else 1

        if user["role"] == "admin" and new_status == 0:
            active_admins = db.execute("""
                SELECT COUNT(*) AS total
                FROM users
                WHERE role='admin' AND is_active=1
            """).fetchone()["total"]

            if active_admins <= 1:
                flash("You cannot deactivate the last active admin.", "error")
                return redirect(url_for("manage_users"))

        db.execute("""
            UPDATE users
            SET is_active=?
            WHERE id=?
        """, (new_status, user_id))

        write_audit_log(
            db,
            "USER_STATUS_CHANGED",
            "user",
            user_id,
            f"Account {user['username']} changed to "
            f"{'Active' if new_status else 'Inactive'}"
        )

    flash("User status updated successfully.", "success")
    return redirect(url_for("manage_users"))


@app.route("/users")
@role_required("admin")
def manage_users():
    with get_db() as db:
        users = db.execute("""
            SELECT id, username, role, is_active
            FROM users
            ORDER BY id
        """).fetchall()

    return render_template("users.html", users=users)

# --------------------------------------------------
# AUDIT LOG VIEWER
# --------------------------------------------------
@app.route("/audit-logs")
@role_required("admin", "owner")
def audit_logs():

    with get_db() as db:
        logs = db.execute("""
            SELECT
                a.id,
                a.action,
                a.entity_type,
                a.entity_id,
                a.details,
                a.created_at,
                u.username
            FROM audit_logs a
            LEFT JOIN users u ON u.id = a.user_id
            ORDER BY a.id DESC
            LIMIT 200
        """).fetchall()

    return render_template(
        "audit_logs.html",
        logs=logs
    )

if __name__ == "__main__":
    init_db()
    app.run(debug=True)