# Airflow 3.4 (slim) plus our ingestion code. DAGs stay thin: the logic lives
# in the `stream` package, which is tested without Airflow.
FROM apache/airflow:slim-3.4.0-python3.12

COPY --chown=airflow:root services/stream /opt/banchan/stream
# Pinning airflow-core stops pip from "upgrading" Airflow while resolving our
# dependencies. psycopg2 is for Airflow's own metadata database.
RUN pip install --no-cache-dir "apache-airflow-core==3.4.0" psycopg2-binary /opt/banchan/stream
