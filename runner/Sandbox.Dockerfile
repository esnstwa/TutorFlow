FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends libseccomp2 \
    && rm -rf /var/lib/apt/lists/*
COPY --chmod=0444 launch.py /usr/local/lib/tutorflow_launch.py
ENTRYPOINT ["/usr/local/bin/python", "-I", "-B", "-u", "/usr/local/lib/tutorflow_launch.py"]
