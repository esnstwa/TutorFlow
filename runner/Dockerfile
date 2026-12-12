FROM docker:29-cli AS cli
FROM python:3.12-slim
COPY --from=cli /usr/local/bin/docker /usr/local/bin/docker
COPY gateway.py /opt/tutorflow/gateway.py
WORKDIR /opt/tutorflow
CMD ["python", "-I", "-u", "gateway.py"]
