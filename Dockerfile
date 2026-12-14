FROM python:3.13-slim
RUN useradd -u 10001 -m app && mkdir /vpn /data && chown app /vpn /data
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app app
COPY static static
USER app
ENV VPN_DIR=/vpn DB_PATH=/data/osint.db PROXY_URL=socks5h://tunnel:1080
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
