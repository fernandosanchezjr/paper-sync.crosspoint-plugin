FROM python:3.12-alpine
COPY app.py /app/app.py
# A new named volume takes this folder's owner, so the service can write to it without running as root.
RUN mkdir /state && chown 1000:1000 /state
VOLUME /state
USER 1000:1000
EXPOSE 8000
STOPSIGNAL SIGINT
CMD ["python", "-I", "/app/app.py"]
