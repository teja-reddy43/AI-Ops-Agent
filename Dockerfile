FROM python:3.12-slim AS build
WORKDIR /src
COPY pyproject.toml README.md ./
COPY ops_agent ./ops_agent
RUN pip install --no-cache-dir --prefix=/install .

FROM python:3.12-slim
COPY --from=build /install /usr/local
RUN useradd --uid 10001 --create-home agent
USER 10001
ENTRYPOINT ["ops-agent"]
CMD ["scan"]
