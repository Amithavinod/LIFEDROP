import sqlite3
import os

db_path = 'db.sqlite3'
print("Checking db:", os.path.abspath(db_path), "Size:", os.path.getsize(db_path))

conn = sqlite3.connect(db_path)
cur = conn.cursor()
tables = [t[0] for t in cur.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]

found = False
for t in tables:
    try:
        rows = cur.execute(f'SELECT * FROM "{t}"').fetchall()
        matching = [r for r in rows if any('anamika' in str(v).lower() for v in r)]
        if matching:
            found = True
            print(f"Table '{t}': {len(matching)} matching rows:")
            cols = [c[1] for c in cur.execute(f"PRAGMA table_info('{t}')").fetchall()]
            print("  Cols:", cols)
            for m in matching:
                print("  Row:", m)
    except Exception as e:
        pass

if not found:
    print("No rows containing 'anamika' found in db.sqlite3.")
    print("All auth_user rows:")
    for u in cur.execute("SELECT id, username, email FROM auth_user").fetchall():
        print(" ", u)
    print("All myapp_user_table rows:")
    for ut in cur.execute("SELECT id, name, email, phone, role FROM myapp_user_table").fetchall():
        print(" ", ut)
    print("All myapp_donor_table rows:")
    for d in cur.execute("SELECT id, blood_group, last_donation_date, eligibility_status FROM myapp_donor_table").fetchall():
        print(" ", d)

conn.close()
