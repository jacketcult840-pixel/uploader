FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd -m -u 10001 studio && mkdir /data && chown studio /data
COPY *.py ./
COPY .streamlit/config.toml .streamlit/config.toml
ENV UPLOADER_DATA=/data PORT=8501
USER studio
EXPOSE 8501
CMD ["sh","-c","exec python -m streamlit run app.py --server.address=0.0.0.0 --server.port=$PORT --global.developmentMode=false --server.headless=true --server.fileWatcherType=none --browser.gatherUsageStats=false"]
