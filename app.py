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

    # Felder für den endgültigen Auftragsabschluss
    order_columns = [
        row["name"]
        for row in conn.execute("PRAGMA table_info(orders)").fetchall()
    ]

    if "closed_by" not in order_columns:
        conn.execute("""
            ALTER TABLE orders
            ADD COLUMN closed_by TEXT
        """)

    if "closed_at" not in order_columns:
        conn.execute("""
            ALTER TABLE orders
            ADD COLUMN closed_at TEXT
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




@app.route("/order/<int:order_id>/take", methods=["POST"])
def take_order(order_id):
    employee_id = session.get("employee_id")

    if not employee_id:
        return redirect(url_for("production"))

    conn = get_db_connection()

    # Mitarbeiter prüfen
    employee = conn.execute("""
        SELECT *
        FROM employees
        WHERE id = ? AND is_active = 1
    """, (employee_id,)).fetchone()

    if employee is None:
        conn.close()
        session.pop("employee_id", None)
        session.pop("employee_name", None)
        return redirect(url_for("production"))

    # Prüfen, ob der Mitarbeiter bereits einen Auftrag bearbeitet
    employee_active_session = conn.execute("""
        SELECT *
        FROM work_sessions
        WHERE employee_id = ?
          AND finished_at IS NULL
    """, (employee_id,)).fetchone()

    if employee_active_session is not None:
        conn.close()
        return redirect(url_for(
            "order_details",
            order_id=employee_active_session["order_id"]
        ))

    # Auftrag prüfen
    order = conn.execute("""
        SELECT *
        FROM orders
        WHERE id = ?
    """, (order_id,)).fetchone()

    if order is None or order["status"] == "Abgeschlossen":
        conn.close()
        return redirect(url_for("production"))

    # Prüfen, ob der Auftrag bereits übernommen wurde
    active_session = conn.execute("""
        SELECT *
        FROM work_sessions
        WHERE order_id = ?
          AND finished_at IS NULL
    """, (order_id,)).fetchone()

    if active_session is not None:
        conn.close()
        return redirect(url_for("production"))

    try:
        # Neue Arbeitssitzung starten
        conn.execute("""
            INSERT INTO work_sessions (
                order_id,
                employee_id,
                employee_name,
                started_at
            )
            VALUES (?, ?, ?, datetime('now', 'localtime'))
        """, (
            order_id,
            employee["id"],
            employee["name"]
        ))

        # Auftragsstatus aktualisieren
        conn.execute("""
            UPDATE orders
            SET status = 'In Bearbeitung'
            WHERE id = ?
        """, (order_id,))

        conn.commit()

    except sqlite3.IntegrityError:
        conn.rollback()

    finally:
        conn.close()

    return redirect(url_for("order_details", order_id=order_id))




@app.route("/order/<int:order_id>/finish-work", methods=["POST"])
def finish_work(order_id):
    employee_id = session.get("employee_id")

    if not employee_id:
        return redirect(url_for("production"))

    # Количество произведённого товара — необязательно
    quantity_text = request.form.get("produced_quantity", "").strip()

    if quantity_text:
        try:
            produced_quantity = float(quantity_text.replace(",", "."))
            if produced_quantity < 0:
                return "Количество не может быть отрицательным", 400
        except ValueError:
            return "Введите корректное количество", 400
    else:
        produced_quantity = None

    conn = get_db_connection()

    active_session = conn.execute("""
        SELECT *
        FROM work_sessions
        WHERE order_id = ?
          AND employee_id = ?
          AND finished_at IS NULL
    """, (order_id, employee_id)).fetchone()

    if active_session is None:
        conn.close()
        return redirect(url_for("production"))

    conn.execute("""
        UPDATE work_sessions
        SET
            finished_at = datetime('now', 'localtime'),
            duration_minutes = MAX(
                0,
                CAST(
                    (julianday(datetime('now', 'localtime'))
                    - julianday(started_at)) * 1440
                    AS INTEGER
                )
            ),
            produced_quantity = ?
        WHERE id = ?
    """, (produced_quantity, active_session["id"]))

    conn.commit()
    conn.close()

    return redirect(url_for("production"))


@app.route("/order/<int:order_id>/close", methods=["POST"])
def close_order(order_id):
    employee_id = session.get("employee_id")

    if not employee_id:
        return redirect(url_for("production"))

    quantity_text = request.form.get("last_quantity", "").strip()

    if not quantity_text:
        return "Bitte geben Sie die Menge der letzten Serie ein.", 400

    try:
        last_quantity = float(quantity_text.replace(",", "."))
        if last_quantity < 0:
            return "Die Menge darf nicht negativ sein.", 400
    except ValueError:
        return "Bitte geben Sie eine gültige Menge ein.", 400

    conn = get_db_connection()

    employee = conn.execute("""
        SELECT *
        FROM employees
        WHERE id = ? AND is_active = 1
    """, (employee_id,)).fetchone()

    if employee is None:
        conn.close()
        return redirect(url_for("production"))

    order = conn.execute("""
        SELECT *
        FROM orders
        WHERE id = ?
    """, (order_id,)).fetchone()

    if order is None or order["status"] == "Abgeschlossen":
        conn.close()
        return redirect(url_for("production"))

    active_session = conn.execute("""
        SELECT *
        FROM work_sessions
        WHERE order_id = ?
          AND employee_id = ?
          AND finished_at IS NULL
    """, (order_id, employee_id)).fetchone()

    if active_session is None:
        conn.close()
        return redirect(url_for("order_details", order_id=order_id))

    conn.execute("""
        UPDATE work_sessions
        SET
            finished_at = datetime('now', 'localtime'),
            duration_minutes = MAX(
                0,
                CAST(
                    (julianday(datetime('now', 'localtime'))
                    - julianday(started_at)) * 1440
                    AS INTEGER
                )
            ),
            produced_quantity = ?
        WHERE id = ?
    """, (last_quantity, active_session["id"]))

    conn.execute("""
        UPDATE orders
        SET
            status = 'Abgeschlossen',
            closed_by = ?,
            closed_at = datetime('now', 'localtime')
        WHERE id = ?
    """, (employee["name"], order_id))

    conn.commit()
    conn.close()

    return redirect(url_for("order_details", order_id=order_id))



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

    active_session = conn.execute("""
        SELECT *
        FROM work_sessions
        WHERE order_id = ? AND finished_at IS NULL
    """, (order_id,)).fetchone()

    # Produktionsverlauf des Auftrags
    work_history = conn.execute("""
        SELECT *
        FROM work_sessions
        WHERE order_id = ?
          AND finished_at IS NOT NULL
        ORDER BY started_at DESC
    """, (order_id,)).fetchall()

    # Gesamtarbeitszeit
    total_work_minutes = conn.execute("""
        SELECT COALESCE(SUM(duration_minutes), 0)
        FROM work_sessions
        WHERE order_id = ?
    """, (order_id,)).fetchone()[0]

    # Gesamtproduktionsmenge
    total_produced = conn.execute("""
        SELECT COALESCE(SUM(produced_quantity), 0)
        FROM work_sessions
        WHERE order_id = ?
    """, (order_id,)).fetchone()[0]

    conn.close()

    if order is None:
        return "Auftrag nicht gefunden", 404

    return render_template(
        "order_details.html",
        order=order,
        batches=batches,
        active_session=active_session,
        work_history=work_history,
        total_work_minutes=total_work_minutes,
        total_produced=total_produced,
        selected_employee_id=session.get("employee_id")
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



