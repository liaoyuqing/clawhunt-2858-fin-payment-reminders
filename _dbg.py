
import os
from sqlalchemy import create_engine, text
eng = create_engine(os.environ["DATABASE_URL"])
with eng.begin() as c:
    c.execute(text("SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname='dazi_test16' AND pid <> pg_backend_pid() AND usename='postgres' AND application_name NOT LIKE '%psql%'"))
