import sqlite3
import os
from datetime import datetime, date
from calendar import monthrange
from flask import Flask, render_template, request, redirect, url_for
from datetime import datetime, date, timedelta

app = Flask(__name__)
DB_PATH = os.environ.get('DB_PATH', '/data/Budget.db')

# ─── Database helpers ───────────────────────────────────────────────

def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn

def init_db():
    conn = get_db()
    conn.execute("""CREATE TABLE IF NOT EXISTS "categories" (
        "id" INTEGER NOT NULL UNIQUE,
        "category" TEXT NOT NULL UNIQUE,
        "type" TEXT NOT NULL DEFAULT 'F',
        PRIMARY KEY("id" AUTOINCREMENT)
    )""")
    conn.execute("""CREATE TABLE IF NOT EXISTS "budget" (
        "id" INTEGER NOT NULL UNIQUE,
        "category" INTEGER NOT NULL,
        "budget" NUMERIC NOT NULL,
        "date_updated" TEXT NOT NULL,
        PRIMARY KEY("id" AUTOINCREMENT),
        FOREIGN KEY("category") REFERENCES "categories"("id")
    )""")
    conn.execute("""CREATE TABLE IF NOT EXISTS "active_category" (
        "id" INTEGER NOT NULL UNIQUE,
        "category_id" INTEGER NOT NULL,
        "is_active" TEXT NOT NULL DEFAULT 'Y',
        "date_updated" TEXT,
        PRIMARY KEY("id" AUTOINCREMENT)
    )""")
    conn.execute("""CREATE TABLE IF NOT EXISTS "expenses" (
        "id" INTEGER NOT NULL UNIQUE,
        "date" DATE NOT NULL,
        "category_id" INTEGER NOT NULL,
        "amount" NUMERIC NOT NULL,
        "description" TEXT,
        PRIMARY KEY("id" AUTOINCREMENT),
        FOREIGN KEY("category_id") REFERENCES "categories"("id")
    )""")
    conn.execute("""CREATE TABLE IF NOT EXISTS "autopay" (
        "id" INTEGER NOT NULL UNIQUE,
        "name" TEXT NOT NULL,
        "amount" NUMERIC NOT NULL,
        "from" TEXT NOT NULL DEFAULT 'WF Checking',
        "date" TEXT,
        "frequency" TEXT,
        "is_variable" TEXT NOT NULL DEFAULT 'N',
        "description" TEXT,
        PRIMARY KEY("id" AUTOINCREMENT)
    )""")
    conn.execute("""CREATE TABLE IF NOT EXISTS "notes" (
        "id" INTEGER NOT NULL UNIQUE,
        "title" TEXT,
        "note" TEXT,
        PRIMARY KEY("id" AUTOINCREMENT)
    )""")
    conn.execute("""CREATE TABLE IF NOT EXISTS "autopay_log" (
        "id" INTEGER NOT NULL UNIQUE,
        "autopay_id" INTEGER NOT NULL,
        "charge_date" TEXT NOT NULL,
        "is_added" TEXT NOT NULL DEFAULT 'N',
        PRIMARY KEY("id" AUTOINCREMENT),
        FOREIGN KEY("autopay_id") REFERENCES "autopay"("id")
    )""")
    conn.execute("""CREATE TABLE IF NOT EXISTS "balance_check" (
        "id" INTEGER NOT NULL UNIQUE,
        "balance" NUMERIC NOT NULL,
        "date" TEXT NOT NULL,
        "note" TEXT,
        PRIMARY KEY("id" AUTOINCREMENT)
    )""")
    conn.commit()

    # Seed example data if DB is blank
    cat_count = conn.execute("SELECT COUNT(*) FROM categories").fetchone()[0]
    if cat_count == 0:
        seed_example_data(conn)
    conn.close()


def seed_example_data(conn):
    today = date.today()
    now_str = today.strftime('%Y-%m-%d')

    # Categories
    cats = [
        ('Income', 'I', 2000),
        ('Mortgage', 'F', 1500),
        ('Investing', 'S', 200),
        ('Groceries', 'V', 300),
    ]
    cat_ids = {}
    for name, ctype, budget_val in cats:
        cur = conn.execute("INSERT INTO categories (category, type) VALUES (?, ?)", (name, ctype))
        cid = cur.lastrowid
        cat_ids[name] = cid
        conn.execute("INSERT INTO budget (category, budget, date_updated) VALUES (?, ?, ?)", (cid, budget_val, now_str))
        conn.execute("INSERT INTO active_category (category_id, is_active, date_updated) VALUES (?, 'Y', ?)", (cid, now_str))

    # Expenses (4, 3, 2, 1 days before today)
    expenses = [
        ('Income', 1999, 4),
        ('Mortgage', 1520, 3),
        ('Investing', 200, 2),
        ('Groceries', 215, 1),
    ]
    for name, amount, days_ago in expenses:
        exp_date = (today - timedelta(days=days_ago)).strftime('%Y-%m-%d')
        conn.execute("INSERT INTO expenses (date, category_id, amount, description) VALUES (?, ?, ?, 'Example')",
                     (exp_date, cat_ids[name], amount))

    # Autopay example
    sub_date = (today - timedelta(days=1)).strftime('%Y-%m-%d')
    conn.execute("""INSERT INTO autopay (name, amount, "from", date, frequency, is_variable, description)
                    VALUES ('Subscription', 15, '', ?, 'monthly', 'N', 'Example')""", (sub_date,))

    conn.commit()

def get_budget_for_month(conn, category_id, year, month):
    last_day = monthrange(year, month)[1]
    end_of_month = f"{year}-{month:02d}-{last_day:02d}"
    row = conn.execute("""
        SELECT budget FROM budget
        WHERE category = ? AND date_updated <= ?
        ORDER BY date_updated DESC LIMIT 1
    """, (category_id, end_of_month)).fetchone()
    return row['budget'] if row else 0

def is_category_active(conn, category_id, year, month):
    last_day = monthrange(year, month)[1]
    end_of_month = f"{year}-{month:02d}-{last_day:02d}"
    row = conn.execute("""
        SELECT is_active FROM active_category
        WHERE category_id = ? AND date_updated <= ?
        ORDER BY date_updated DESC LIMIT 1
    """, (category_id, end_of_month)).fetchone()
    return row['is_active'] == 'Y' if row else False

def get_actuals(conn, category_id, year, month):
    first = f"{year}-{month:02d}-01"
    last_day = monthrange(year, month)[1]
    last = f"{year}-{month:02d}-{last_day:02d}"
    row = conn.execute("""
        SELECT COALESCE(SUM(amount), 0) AS total FROM expenses
        WHERE category_id = ? AND date >= ? AND date <= ?
    """, (category_id, first, last)).fetchone()
    return row['total']

@app.context_processor
def inject_autopay_flag():
    try:
        conn = get_db()
        count = conn.execute("SELECT COUNT(*) FROM autopay_log WHERE is_added='N'").fetchone()[0]
        conn.close()
        return {'has_pending_autopay': count > 0}
    except Exception:
        return {'has_pending_autopay': False}

# ─── Autopay helpers ────────────────────────────────────────────────

MONTHS = {'jan':1,'feb':2,'mar':3,'apr':4,'may':5,'jun':6,
          'jul':7,'aug':8,'sep':9,'oct':10,'nov':11,'dec':12}

def parse_autopay_date(date_str):
    if not date_str:
        return None, None
    date_str = date_str.strip().lower()
    if '-' in date_str:
        parts = date_str.split('-', 1)
        day = int(parts[0].strip())
        mon = MONTHS.get(parts[1].strip())
        return day, mon
    else:
        return int(date_str.strip()), None

def generate_log_entries(conn, today):
    """Create log entries only for charges that fell due in the last 30 days."""
    cutoff = today - timedelta(days=30)
    rows = conn.execute("SELECT * FROM autopay").fetchall()
    for row in rows:
        day, mon = parse_autopay_date(row['date'])
        if day is None:
            continue
        freq = (row['frequency'] or '').strip().lower()
        candidates = []

        if freq in ('monthly', 'm'):
            for m_offset in range(0, 2):
                y = today.year + (today.month - 1 + m_offset - 1) // 12
                m = (today.month - 1 + m_offset - 1) % 12 + 1
                d = min(day, monthrange(y, m)[1])
                candidates.append(date(y, m, d))
        elif freq in ('yearly', 'y', 'annual'):
            m = mon or today.month
            for y in range(today.year - 1, today.year + 1):
                d = min(day, monthrange(y, m)[1])
                candidates.append(date(y, m, d))
        elif freq in ('biannually', 'biannual', '6 months', 'semi-annual', 'semiannual'):
            m = mon or today.month
            for y in range(today.year - 1, today.year + 1):
                for offset in (0, 6):
                    mm = (m - 1 + offset) % 12 + 1
                    yy = y + (m - 1 + offset) // 12
                    d = min(day, monthrange(yy, mm)[1])
                    candidates.append(date(yy, mm, d))
        elif freq in ('quarterly', 'q'):
            m = mon or today.month
            for y in range(today.year - 1, today.year + 1):
                for offset in (0, 3, 6, 9):
                    mm = (m - 1 + offset) % 12 + 1
                    yy = y + (m - 1 + offset) // 12
                    d = min(day, monthrange(yy, mm)[1])
                    candidates.append(date(yy, mm, d))
        elif freq in ('biweekly', 'bi-weekly'):
            # Every 2 weeks from the reference date
            ref = date(today.year, mon or today.month, day)
            for i in range(-4, 5):
                c = ref + timedelta(weeks=2 * i)
                candidates.append(c)
        elif freq in ('weekly', 'w'):
            ref = date(today.year, mon or today.month, day)
            for i in range(-5, 6):
                c = ref + timedelta(weeks=i)
                candidates.append(c)
        else:
            for m_offset in range(0, 2):
                y = today.year + (today.month - 1 + m_offset - 1) // 12
                m = (today.month - 1 + m_offset - 1) % 12 + 1
                d = min(day, monthrange(y, m)[1])
                candidates.append(date(y, m, d))

        for c in candidates:
            if c > today or c < cutoff:
                continue
            c_str = c.strftime('%Y-%m-%d')
            existing = conn.execute(
                "SELECT id FROM autopay_log WHERE autopay_id=? AND charge_date=?",
                (row['id'], c_str)
            ).fetchone()
            if not existing:
                conn.execute(
                    "INSERT INTO autopay_log (autopay_id, charge_date, is_added) VALUES (?, ?, 'N')",
                    (row['id'], c_str)
                )
            # Auto-delete dismissed entries older than 60 days
        cutoff_60 = (today - timedelta(days=60)).strftime('%Y-%m-%d')
        conn.execute("DELETE FROM autopay_log WHERE is_added='Y' AND charge_date < ?", (cutoff_60,))
    conn.commit()


def get_next_upcoming(conn, today):
    """For each autopay entry, find the next charge date >= today."""
    rows = conn.execute("SELECT * FROM autopay").fetchall()
    results = []
    for row in rows:
        day, mon = parse_autopay_date(row['date'])
        if day is None:
            continue
        freq = (row['frequency'] or '').strip().lower()
        candidates = []

        if freq in ('monthly', 'm'):
            for m_offset in range(0, 13):
                y = today.year + (today.month - 1 + m_offset) // 12
                m = (today.month - 1 + m_offset) % 12 + 1
                d = min(day, monthrange(y, m)[1])
                candidates.append(date(y, m, d))
        elif freq in ('yearly', 'y', 'annual'):
            m = mon or today.month
            for y in range(today.year, today.year + 2):
                d = min(day, monthrange(y, m)[1])
                candidates.append(date(y, m, d))
        elif freq in ('biannually', 'biannual', '6 months', 'semi-annual', 'semiannual'):
            m = mon or today.month
            for y in range(today.year, today.year + 2):
                for offset in (0, 6):
                    mm = (m - 1 + offset) % 12 + 1
                    yy = y + (m - 1 + offset) // 12
                    d = min(day, monthrange(yy, mm)[1])
                    candidates.append(date(yy, mm, d))
        elif freq in ('quarterly', 'q'):
            m = mon or today.month
            for y in range(today.year, today.year + 2):
                for offset in (0, 3, 6, 9):
                    mm = (m - 1 + offset) % 12 + 1
                    yy = y + (m - 1 + offset) // 12
                    d = min(day, monthrange(yy, mm)[1])
                    candidates.append(date(yy, mm, d))
        elif freq in ('biweekly', 'bi-weekly'):
            ref = date(today.year, mon or today.month, day)
            for i in range(0, 27):
                c = ref + timedelta(weeks=2 * i)
                if c < today:
                    c = ref + timedelta(weeks=2 * (i + 1))
                candidates.append(c)
        elif freq in ('weekly', 'w'):
            ref = date(today.year, mon or today.month, day)
            for i in range(0, 53):
                c = ref + timedelta(weeks=i)
                if c < today:
                    c = ref + timedelta(weeks=(i + 1))
                candidates.append(c)
        else:
            for m_offset in range(0, 13):
                y = today.year + (today.month - 1 + m_offset) // 12
                m = (today.month - 1 + m_offset) % 12 + 1
                d = min(day, monthrange(y, m)[1])
                candidates.append(date(y, m, d))

        next_date = None
        for c in sorted(candidates):
            if c >= today:
                next_date = c
                break

        if next_date:
            c_str = next_date.strftime('%Y-%m-%d')
            already = conn.execute(
                "SELECT id FROM autopay_log WHERE autopay_id=? AND charge_date=? AND is_added='N'",
                (row['id'], c_str)
            ).fetchone()
            if not already:
                results.append({
                    'log_id': None,
                    'autopay_id': row['id'],
                    'name': row['name'],
                    'amount': row['amount'],
                    'frequency': row['frequency'],
                    'charge_date': c_str,
                })
    results.sort(key=lambda x: x['charge_date'])
    return results


def get_pending_charges(conn):
    return conn.execute("""
        SELECT al.id as log_id, al.charge_date, ap.name, ap.amount, ap.frequency
        FROM autopay_log al
        JOIN autopay ap ON al.autopay_id = ap.id
        WHERE al.is_added = 'N'
        ORDER BY al.charge_date ASC
    """).fetchall()

# ─── Routes ─────────────────────────────────────────────────────────

@app.route('/')
def index():
    return redirect(url_for('budget_page'))

# ── Budget ──
@app.route('/budget')
def budget_page():
    today = date.today()
    year = request.args.get('year', type=int, default=today.year)
    month = request.args.get('month', type=int, default=today.month)
    conn = get_db()
    cats = conn.execute("SELECT * FROM categories ORDER BY category").fetchall()
    groups = {'F': [], 'V': [], 'S': [], 'I': []}
    for c in cats:
        if not is_category_active(conn, c['id'], year, month):
            continue
        b = get_budget_for_month(conn, c['id'], year, month)
        a = get_actuals(conn, c['id'], year, month)
        groups[c['type']].append({'id': c['id'], 'name': c['category'], 'type': c['type'],
                                  'budget': b, 'actuals': a, 'balance': b - a})
    conn.close()

    group_totals = {}
    for g in ['F', 'V', 'S', 'I']:
        group_totals[g] = {
            'budget': sum(r['budget'] for r in groups[g]),
            'actuals': sum(r['actuals'] for r in groups[g]),
            'balance': sum(r['balance'] for r in groups[g]),
        }

    totals = {
        'budget': group_totals['F']['budget'] + group_totals['V']['budget'] + group_totals['S']['budget'],
        'actuals': group_totals['F']['actuals'] + group_totals['V']['actuals'] + group_totals['S']['actuals'],
        'balance': group_totals['I']['actuals'] - (group_totals['F']['actuals'] + group_totals['V']['actuals'] + group_totals['S']['actuals']),
    }

    return render_template('budget.html', groups=groups, group_totals=group_totals, totals=totals,
                           year=year, month=month,
                           months=range(1,13), years=range(today.year-5, today.year+2))

@app.route('/budget/update', methods=['POST'])
def budget_update():
    cat_id = request.form['category_id']
    new_budget = float(request.form['budget'])
    today = date.today()
    now_str = today.strftime('%Y-%m-%d')
    ym = today.strftime('%Y-%m')
    conn = get_db()
    row = conn.execute("""
        SELECT id FROM budget WHERE category = ? AND strftime('%Y-%m', date_updated) = ?
    """, (cat_id, ym)).fetchone()
    if row:
        conn.execute("UPDATE budget SET budget = ?, date_updated = ? WHERE id = ?",
                     (new_budget, now_str, row['id']))
    else:
        conn.execute("INSERT INTO budget (category, budget, date_updated) VALUES (?, ?, ?)",
                     (cat_id, new_budget, now_str))
    conn.commit()
    conn.close()
    return redirect(url_for('budget_page', year=today.year, month=today.month))

# ── Expenses ──
@app.route('/expenses')
def expenses_page():
    today = date.today()
    year = request.args.get('year', type=int, default=today.year)
    month = request.args.get('month', type=int, default=today.month)
    quarter = request.args.get('quarter', type=int, default=None)
    default_date = request.args.get('default_date', default=today.strftime('%Y-%m-%d'))
    conn = get_db()
    cats = conn.execute("SELECT * FROM categories ORDER BY category").fetchall()
    cat_map = {c['id']: c['category'] for c in cats}

    where = []
    if quarter:
        start_m = (quarter - 1) * 3 + 1
        end_m = start_m + 2
        where.append(f"date >= '{year}-{start_m:02d}-01' AND date <= '{year}-{end_m:02d}-{monthrange(year,end_m)[1]:02d}'")
    elif month:
        last_day = monthrange(year, month)[1]
        where.append(f"date >= '{year}-{month:02d}-01' AND date <= '{year}-{month:02d}-{last_day:02d}'")

    sql = "SELECT * FROM expenses"
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY date DESC"
    expenses = conn.execute(sql).fetchall()
    conn.close()
    return render_template('expenses.html', expenses=expenses, cats=cats, cat_map=cat_map,
                           year=year, month=month, quarter=quarter,
                           default_date=default_date,
                           months=range(1,13), years=range(today.year-5, today.year+2),
                           quarters=[1,2,3,4])

@app.route('/expenses/add', methods=['POST'])
def expense_add():
    conn = get_db()
    conn.execute("INSERT INTO expenses (date, category_id, amount, description) VALUES (?, ?, ?, ?)",
                 (request.form['date'], int(request.form['category_id']),
                  float(request.form['amount']), request.form.get('description', '')))
    conn.commit(); conn.close()
    return redirect(url_for('expenses_page', default_date=request.form['date']))

@app.route('/expenses/<int:eid>/edit', methods=['POST'])
def expense_edit(eid):
    conn = get_db()
    conn.execute("UPDATE expenses SET date=?, category_id=?, amount=?, description=? WHERE id=?",
                 (request.form['date'], int(request.form['category_id']),
                  float(request.form['amount']), request.form.get('description',''), eid))
    conn.commit(); conn.close()
    return redirect(request.referrer or url_for('expenses_page'))

@app.route('/expenses/<int:eid>/delete', methods=['POST'])
def expense_delete(eid):
    conn = get_db()
    conn.execute("DELETE FROM expenses WHERE id=?", (eid,))
    conn.commit(); conn.close()
    return redirect(request.referrer or url_for('expenses_page'))

# ── Categories ──
@app.route('/categories')
def categories_page():
    conn = get_db()
    cats = conn.execute("""
        SELECT c.*, ac.is_active, ac.date_updated as ac_date,
               (SELECT COUNT(*) FROM expenses WHERE category_id = c.id) as tx_count
        FROM categories c
        LEFT JOIN (
            SELECT category_id, is_active, date_updated,
                   ROW_NUMBER() OVER (PARTITION BY category_id ORDER BY date_updated DESC) as rn
            FROM active_category
        ) ac ON c.id = ac.category_id AND ac.rn = 1
        ORDER BY c.category
    """).fetchall()
    conn.close()
    return render_template('categories.html', cats=cats)

@app.route('/categories/<int:cid>/delete', methods=['POST'])
def category_delete(cid):
    conn = get_db()
    has_tx = conn.execute("SELECT COUNT(*) FROM expenses WHERE category_id=?", (cid,)).fetchone()[0]
    if has_tx > 0:
        conn.close()
        return redirect(url_for('categories_page'))
    conn.execute("DELETE FROM budget WHERE category=?", (cid,))
    conn.execute("DELETE FROM active_category WHERE category_id=?", (cid,))
    conn.execute("DELETE FROM categories WHERE id=?", (cid,))
    conn.commit(); conn.close()
    return redirect(url_for('categories_page'))

@app.route('/categories/add', methods=['POST'])
def category_add():
    name = request.form['name'].strip()
    ctype = request.form.get('type', 'F')
    today = date.today().strftime('%Y-%m-%d')
    conn = get_db()
    cur = conn.execute("INSERT INTO categories (category, type) VALUES (?, ?)", (name, ctype))
    cat_id = cur.lastrowid
    conn.execute("INSERT INTO budget (category, budget, date_updated) VALUES (?, 0, ?)", (cat_id, today))
    conn.execute("INSERT INTO active_category (category_id, is_active, date_updated) VALUES (?, 'Y', ?)", (cat_id, today))
    conn.commit(); conn.close()
    return redirect(url_for('categories_page'))

@app.route('/categories/<int:cid>/toggle', methods=['POST'])
def category_toggle(cid):
    today = date.today()
    now_str = today.strftime('%Y-%m-%d')
    ym = today.strftime('%Y-%m')
    conn = get_db()
    row = conn.execute("""
        SELECT id, is_active FROM active_category
        WHERE category_id = ? AND strftime('%Y-%m', date_updated) = ?
    """, (cid, ym)).fetchone()
    if row:
        new_state = 'N' if row['is_active'] == 'Y' else 'Y'
        conn.execute("UPDATE active_category SET is_active = ?, date_updated = ? WHERE id = ?",
                     (new_state, now_str, row['id']))
    else:
        last = conn.execute("""
            SELECT is_active FROM active_category
            WHERE category_id = ? ORDER BY date_updated DESC LIMIT 1
        """, (cid,)).fetchone()
        new_state = 'N' if (last and last['is_active'] == 'Y') else 'Y'
        conn.execute("INSERT INTO active_category (category_id, is_active, date_updated) VALUES (?, ?, ?)",
                     (cid, new_state, now_str))
    conn.commit(); conn.close()
    return redirect(url_for('categories_page'))

# ── Autopay ──
@app.route('/autopay')
def autopay_page():
    today = date.today()
    two_weeks = (today + timedelta(days=14)).strftime('%Y-%m-%d')
    conn = get_db()
    generate_log_entries(conn, today)
    rows = conn.execute("SELECT * FROM autopay ORDER BY name").fetchall()
    pending = get_pending_charges(conn)
    upcoming = get_next_upcoming(conn, today)
    conn.close()
    return render_template('autopay.html', rows=rows, pending=pending, upcoming=upcoming,
                           today=today, two_weeks=two_weeks)

@app.route('/autopay/add', methods=['POST'])
def autopay_add():
    conn = get_db()
    conn.execute("""INSERT INTO autopay (name, amount, "from", date, frequency, is_variable, description)
                    VALUES (?, ?, ?, ?, ?, ?, ?)""",
                 (request.form['name'], float(request.form['amount']),
                  request.form.get('from', 'WF Checking'), request.form.get('date',''),
                  request.form.get('frequency',''), request.form.get('is_variable','N'),
                  request.form.get('description','')))
    conn.commit(); conn.close()
    return redirect(url_for('autopay_page'))

@app.route('/autopay/<int:aid>/edit', methods=['POST'])
def autopay_edit(aid):
    conn = get_db()
    conn.execute("""UPDATE autopay SET name=?, amount=?, "from"=?, date=?, frequency=?, is_variable=?, description=?
                    WHERE id=?""",
                 (request.form['name'], float(request.form['amount']),
                  request.form.get('from','WF Checking'), request.form.get('date',''),
                  request.form.get('frequency',''), request.form.get('is_variable','N'),
                  request.form.get('description',''), aid))
    conn.commit(); conn.close()
    return redirect(url_for('autopay_page'))

@app.route('/autopay/<int:aid>/delete', methods=['POST'])
def autopay_delete(aid):
    conn = get_db()
    conn.execute("DELETE FROM autopay_log WHERE autopay_id=?", (aid,))
    conn.execute("DELETE FROM autopay WHERE id=?", (aid,))
    conn.commit(); conn.close()
    return redirect(url_for('autopay_page'))

@app.route('/autopay/log/<int:log_id>/add', methods=['POST'])
def autopay_log_add(log_id):
    conn = get_db()
    conn.execute("UPDATE autopay_log SET is_added='Y' WHERE id=?", (log_id,))
    conn.commit(); conn.close()
    return redirect(url_for('autopay_page'))

# ── Annual ──
@app.route('/annual')
def annual_page():
    today = date.today()
    year = request.args.get('year', type=int, default=today.year)
    conn = get_db()
    cats = conn.execute("SELECT * FROM categories ORDER BY category").fetchall()
    groups = {'F': [], 'V': [], 'S': [], 'I': []}
    for c in cats:
        total_budget = 0
        total_actuals = 0
        for m in range(1, 13):
            if not is_category_active(conn, c['id'], year, m):
                continue
            total_budget += get_budget_for_month(conn, c['id'], year, m)
            total_actuals += get_actuals(conn, c['id'], year, m)
        groups[c['type']].append({'id': c['id'], 'name': c['category'], 'type': c['type'],
                                  'budget': total_budget, 'actuals': total_actuals,
                                  'balance': total_budget - total_actuals})
    conn.close()

    group_totals = {}
    for g in ['F', 'V', 'S', 'I']:
        group_totals[g] = {
            'budget': sum(r['budget'] for r in groups[g]),
            'actuals': sum(r['actuals'] for r in groups[g]),
            'balance': sum(r['balance'] for r in groups[g]),
        }

    totals = {
        'budget': group_totals['F']['budget'] + group_totals['V']['budget'] + group_totals['S']['budget'],
        'actuals': group_totals['F']['actuals'] + group_totals['V']['actuals'] + group_totals['S']['actuals'],
        'balance': group_totals['I']['actuals'] - (group_totals['F']['actuals'] + group_totals['V']['actuals'] + group_totals['S']['actuals']),
    }

    return render_template('annual.html', groups=groups, group_totals=group_totals, totals=totals,
                           year=year, years=range(today.year-5, today.year+2))

# ── Monthly ──
@app.route('/monthly')
def monthly_page():
    today = date.today()
    year = request.args.get('year', type=int, default=today.year)
    conn = get_db()
    cats = conn.execute("SELECT * FROM categories ORDER BY category").fetchall()
    groups = {'F': [], 'V': [], 'S': [], 'I': []}
    for c in cats:
        total_budget = 0
        monthly_actuals = [0] * 12
        for m in range(1, 13):
            if not is_category_active(conn, c['id'], year, m):
                continue
            total_budget += get_budget_for_month(conn, c['id'], year, m)
            monthly_actuals[m - 1] = get_actuals(conn, c['id'], year, m)
        total_actuals = sum(monthly_actuals)
        groups[c['type']].append({'id': c['id'], 'name': c['category'], 'type': c['type'],
                                  'budget': total_budget, 'monthly': monthly_actuals,
                                  'actuals': total_actuals,
                                  'balance': total_budget - total_actuals,
                                  'average': total_actuals / 12})
    conn.close()

    group_totals = {}
    for g in ['F', 'V', 'S', 'I']:
        gt_monthly = [0] * 12
        for r in groups[g]:
            for i in range(12):
                gt_monthly[i] += r['monthly'][i]
        gt_actuals = sum(gt_monthly)
        gt_budget = sum(r['budget'] for r in groups[g])
        group_totals[g] = {
            'budget': gt_budget,
            'actuals': gt_actuals,
            'balance': gt_budget - gt_actuals,
            'monthly': gt_monthly,
            'average': gt_actuals / 12,
        }

    totals = {
        'budget': group_totals['F']['budget'] + group_totals['V']['budget'] + group_totals['S']['budget'],
        'actuals': group_totals['F']['actuals'] + group_totals['V']['actuals'] + group_totals['S']['actuals'],
        'balance': group_totals['I']['actuals'] - (group_totals['F']['actuals'] + group_totals['V']['actuals'] + group_totals['S']['actuals']),
        'monthly': [group_totals['F']['monthly'][i] + group_totals['V']['monthly'][i] + group_totals['S']['monthly'][i] for i in range(12)],
        'average': (group_totals['F']['actuals'] + group_totals['V']['actuals'] + group_totals['S']['actuals']) / 12,
    }

    return render_template('monthly.html', groups=groups, group_totals=group_totals, totals=totals,
                           year=year, years=range(today.year-5, today.year+2))

# ── Notes ──
@app.route('/notes')
def notes_page():
    conn = get_db()
    notes = conn.execute("SELECT * FROM notes ORDER BY title").fetchall()
    conn.close()
    return render_template('notes.html', notes=notes)

@app.route('/notes/add', methods=['POST'])
def note_add():
    conn = get_db()
    conn.execute("INSERT INTO notes (title, note) VALUES (?, ?)",
                 (request.form['title'], request.form['note']))
    conn.commit(); conn.close()
    return redirect(url_for('notes_page'))

@app.route('/notes/<int:nid>/edit', methods=['POST'])
def note_edit(nid):
    conn = get_db()
    conn.execute("UPDATE notes SET title=?, note=? WHERE id=?",
                 (request.form['title'], request.form['note'], nid))
    conn.commit(); conn.close()
    return redirect(url_for('notes_page'))

@app.route('/notes/<int:nid>/delete', methods=['POST'])
def note_delete(nid):
    conn = get_db()
    conn.execute("DELETE FROM notes WHERE id=?", (nid,))
    conn.commit(); conn.close()
    return redirect(url_for('notes_page'))

# ── Sanity Check ──
@app.route('/sanity')
def sanity_page():
    conn = get_db()
    last = conn.execute("SELECT * FROM balance_check ORDER BY date DESC LIMIT 1").fetchone()
    history = conn.execute("SELECT * FROM balance_check ORDER BY date DESC").fetchall()
    expected = None
    if last:
        last_date = last['date']
        today_str = date.today().strftime('%Y-%m-%d')
        rows = conn.execute("""
            SELECT e.amount, c.type FROM expenses e
            JOIN categories c ON e.category_id = c.id
            WHERE e.date > ? AND e.date <= ?
        """, (last_date, today_str)).fetchall()
        delta = 0
        for r in rows:
            if r['type'] == 'I':
                delta += r['amount']
            else:
                delta -= r['amount']
        expected = last['balance'] + delta
    conn.close()
    return render_template('sanity.html', last=last, expected=expected, history=history)

@app.route('/sanity/set', methods=['POST'])
def sanity_set():
    conn = get_db()
    count = conn.execute("SELECT COUNT(*) FROM balance_check").fetchone()[0]
    if count >= 15:
        conn.execute("DELETE FROM balance_check WHERE id = (SELECT id FROM balance_check ORDER BY date ASC LIMIT 1)")
    conn.execute("INSERT INTO balance_check (balance, date, note) VALUES (?, ?, ?)",
                 (float(request.form['balance']), date.today().strftime('%Y-%m-%d'),
                  request.form.get('note', '')))
    conn.commit(); conn.close()
    return redirect(url_for('sanity_page'))

# EASTER EGG (remove if you submit this!!)
@app.route('/gigi')
def gigi_page():
    return render_template('gigi.html')

#Help page
@app.route('/help')
def help_page():
    return render_template('help.html')

# ─── Main ───────────────────────────────────────────────────────────
if __name__ == '__main__':
    init_db()
    app.run(host='0.0.0.0', port=5000)
