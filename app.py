from flask import Flask, render_template, request, redirect, url_for, session
import sqlite3


app = Flask(__name__)
app.secret_key = "2m-production-secret-key"

DATABASE = "database/production.db"


def get_db_connection():
    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_db_connection()

    # Таблица продуктов
    conn.execute("""
        CREATE TABLE IF NOT EXISTS products (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            packaging TEXT NOT NULL
        )
    """)

    # Добавляем стандартные продукты, если таблица пустая
    cursor = conn.execute("SELECT COUNT(*) FROM products")

    if cursor.fetchone()[0] == 0:
        conn.executemany(
            "INSERT INTO products (name, packaging) VALUES (?, ?)",
            [
                ("Sand", "Eimer – 8 Liter"),
                ("Sand", "Karton – 6 kg"),
                ("Diesel Pro", "Flasche – 500 ml"),
                ("Diesel Clean", "Flasche – 1 Liter")
            ]
        )

    # Таблица заказов
    conn.execute("""
        CREATE TABLE IF NOT EXISTS orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            order_number TEXT NOT NULL,
            customer TEXT NOT NULL,
            product_id INTEGER NOT NULL,
            quantity REAL NOT NULL,
            deadline TEXT,
            instructions TEXT,
            status TEXT DEFAULT 'Offen',
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (product_id) REFERENCES products(id)
        )
    """)

    # Таблица партий (Chargennummer)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS order_batches (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            order_id INTEGER NOT NULL,
            batch_number TEXT NOT NULL,
            produced_quantity TEXT,
            FOREIGN KEY (order_id) REFERENCES orders(id)
        )
    """)

    # Таблица сотрудников
    conn.execute("""
        CREATE TABLE IF NOT EXISTS employees (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            is_active INTEGER DEFAULT 1
        )
    """)

    # Таблица рабочих сессий
    conn.execute("""
        CREATE TABLE IF NOT EXISTS work_sessions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            order_id INTEGER NOT NULL,
            employee_id INTEGER NOT NULL,
            employee_name TEXT NOT NULL,
            started_at TEXT NOT NULL,
            finished_at TEXT,
            duration_minutes INTEGER,
            produced_quantity REAL,
            FOREIGN KEY (order_id) REFERENCES orders(id),
            FOREIGN KEY (employee_id) REFERENCES employees(id)
        )
    """)
    # Один активный сотрудник на один заказ
    conn.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS
        one_active_session_per_order
        ON work_sessions(order_id)
        WHERE finished_at IS NULL
    """)

    conn.commit()
    conn.close()


@app.route("/")
def home():
    conn = get_db_connection()

    orders = conn.execute("""
        SELECT
            orders.*,
            products.name AS product_name,
            products.packaging AS packaging
        FROM orders
        JOIN products ON orders.product_id = products.id
        ORDER BY orders.id DESC
    """).fetchall()

    open_count = conn.execute(
        "SELECT COUNT(*) FROM orders WHERE status = 'Offen'"
    ).fetchone()[0]

    progress_count = conn.execute(
        "SELECT COUNT(*) FROM orders WHERE status = 'In Bearbeitung'"
    ).fetchone()[0]

    completed_count = conn.execute(
        "SELECT COUNT(*) FROM orders WHERE status = 'Abgeschlossen'"
    ).fetchone()[0]

    conn.close()

    return render_template(
        "index.html",
        orders=orders,
        open_count=open_count,
        progress_count=progress_count,
        completed_count=completed_count
    )


@app.route("/employees")
def employees():
    conn = get_db_connection()

    employees = conn.execute("""
        SELECT *
        FROM employees
        WHERE is_active = 1
        ORDER BY name
    """).fetchall()

    conn.close()

    return render_template(
        "employees.html",
        employees=employees
    )

@app.route("/production")
def production():
    conn = get_db_connection()

    # Проверяем, выбран ли сотрудник
    selected_employee = None

    if session.get("employee_id"):
        selected_employee = conn.execute("""
            SELECT *
            FROM employees
            WHERE id = ? AND is_active = 1
        """, (session["employee_id"],)).fetchone()

        # Если сотрудник больше не активен — сбрасываем выбор
        if selected_employee is None:
            session.pop("employee_id", None)
            session.pop("employee_name", None)

    # Список сотрудников
    employees = conn.execute("""
        SELECT *
        FROM employees
        WHERE is_active = 1
        ORDER BY name
    """).fetchall()

    # Список незавершённых заказов
    orders = conn.execute("""
        SELECT
            orders.*,
            products.name AS product_name,
            products.packaging AS packaging,
            work_sessions.employee_name AS assigned_employee
        FROM orders
        JOIN products ON orders.product_id = products.id
        LEFT JOIN work_sessions
            ON orders.id = work_sessions.order_id
            AND work_sessions.finished_at IS NULL
        WHERE orders.status != 'Abgeschlossen'
        ORDER BY orders.id DESC
    """).fetchall()

    conn.close()

    return render_template(
        "production.html",
        employees=employees,
        orders=orders,
        selected_employee=selected_employee
    )


@app.route("/production/select-employee/<int:employee_id>", methods=["POST"])
def select_employee(employee_id):
    conn = get_db_connection()

    employee = conn.execute("""
        SELECT *
        FROM employees
        WHERE id = ? AND is_active = 1
    """, (employee_id,)).fetchone()

    conn.close()

    if employee is None:
        return redirect(url_for("production"))

    session["employee_id"] = employee["id"]
    session["employee_name"] = employee["name"]

    return redirect(url_for("production"))


@app.route("/production/change-employee", methods=["POST"])
def production_change_employee():
    session.pop("employee_id", None)
    session.pop("employee_name", None)

    return redirect(url_for("production"))


@app.route("/order/<int:order_id>")
def order_details(order_id):

    conn = get_db_connection()

    order = conn.execute("""
        SELECT
            orders.*,
            products.name AS product_name,
            products.packaging AS packaging
        FROM orders
        JOIN products ON orders.product_id = products.id
        WHERE orders.id = ?
    """, (order_id,)).fetchone()

    batches = conn.execute("""
            SELECT *
            FROM order_batches
            WHERE order_id = ?
            ORDER BY id ASC
        """, (order_id,)).fetchall()

    conn.close()

    if order is None:
        return "Auftrag nicht gefunden", 404

    return render_template(
        "order_details.html",
        order=order,
        batches=batches
    )


@app.route("/create-order", methods=["GET", "POST"])
def create_order():
    conn = get_db_connection()

    if request.method == "POST":
        conn.execute("""
            INSERT INTO orders (
                order_number,
                customer,
                product_id,
                quantity,
                deadline,
                instructions
            )
            VALUES (?, ?, ?, ?, ?, ?)
        """, (
            request.form["order_number"],
            request.form["customer"],
            request.form["product_id"],
            request.form["quantity"],
            request.form["deadline"],
            request.form["instructions"]
        ))

        conn.commit()
        conn.close()

        return redirect(url_for("home"))

    products = conn.execute(
        "SELECT * FROM products"
    ).fetchall()

    conn.close()

    return render_template(
        "create_order.html",
        products=products
    )

@app.route("/order/<int:order_id>/add-batch", methods=["POST"])
def add_batch(order_id):
    batch_number = request.form["batch_number"].strip()
    produced_quantity = request.form.get("produced_quantity", "").strip()

    if not batch_number:
        return redirect(url_for("order_details", order_id=order_id))

    conn = get_db_connection()

    conn.execute("""
        INSERT INTO order_batches (
            order_id,
            batch_number,
            produced_quantity
        )
        VALUES (?, ?, ?)
    """, (
        order_id,
        batch_number,
        produced_quantity or None
    ))

    conn.commit()
    conn.close()

    return redirect(url_for("order_details", order_id=order_id))



@app.route("/batch/<int:batch_id>/edit", methods=["POST"])
def edit_batch(batch_id):
    batch_number = request.form.get("batch_number", "").strip()
    produced_quantity = request.form.get("produced_quantity", "").strip()

    if not batch_number:
        return "Chargennummer darf nicht leer sein", 400

    conn = get_db_connection()

    batch = conn.execute(
        "SELECT * FROM order_batches WHERE id = ?",
        (batch_id,)
    ).fetchone()

    if batch is None:
        conn.close()
        return "Charge nicht gefunden", 404

    conn.execute("""
        UPDATE order_batches
        SET batch_number = ?, produced_quantity = ?
        WHERE id = ?
    """, (
        batch_number,
        produced_quantity or None,
        batch_id
    ))

    conn.commit()
    conn.close()

    return redirect(url_for("order_details", order_id=batch["order_id"]))


@app.route("/batch/<int:batch_id>/delete", methods=["POST"])
def delete_batch(batch_id):
    conn = get_db_connection()

    batch = conn.execute(
        "SELECT * FROM order_batches WHERE id = ?",
        (batch_id,)
    ).fetchone()

    if batch is None:
        conn.close()
        return "Charge nicht gefunden", 404

    order_id = batch["order_id"]

    conn.execute(
        "DELETE FROM order_batches WHERE id = ?",
        (batch_id,)
    )

    conn.commit()
    conn.close()

    return redirect(url_for("order_details", order_id=order_id))


@app.route("/employees/add", methods=["POST"])
def add_employee():
    name = request.form.get("name", "").strip()

    if not name:
        return redirect(url_for("employees"))

    conn = get_db_connection()

    conn.execute(
        "INSERT INTO employees (name) VALUES (?)",
        (name,)
    )

    conn.commit()
    conn.close()

    return redirect(url_for("employees"))


@app.route("/employees/<int:employee_id>/edit", methods=["POST"])
def edit_employee(employee_id):
    name = request.form.get("name", "").strip()

    if not name:
        return redirect(url_for("employees"))

    conn = get_db_connection()

    conn.execute(
        "UPDATE employees SET name = ? WHERE id = ?",
        (name, employee_id)
    )

    conn.commit()
    conn.close()

    return redirect(url_for("employees"))


@app.route("/employees/<int:employee_id>/deactivate", methods=["POST"])
def deactivate_employee(employee_id):
    conn = get_db_connection()

    conn.execute(
        "UPDATE employees SET is_active = 0 WHERE id = ?",
        (employee_id,)
    )

    conn.commit()
    conn.close()

    return redirect(url_for("employees"))


if __name__ == "__main__":
    init_db()
    app.run(debug=True)



