import os
import psycopg2
from dotenv import load_dotenv

load_dotenv()
conn = psycopg2.connect(os.environ["DATABASE_URL"])
cur = conn.cursor()
cur.execute("SELECT 1")
print(cur.fetchone())
cur.execute("SELECT current_database(), version()")
print(cur.fetchone())
conn.close()