FROM eclipse-temurin:8u462-b08-jre

COPY artifacts/dolphinscheduler-3.4.3 /opt/apache-dolphinscheduler-3.4.3-bin.tar.gz
RUN cd /opt && \
    tar -xzf apache-dolphinscheduler-3.4.3-bin.tar.gz && \
    mv apache-dolphinscheduler-3.4.3-bin dolphinscheduler && \
    rm apache-dolphinscheduler-3.4.3-bin.tar.gz

COPY artifacts/dolphinscheduler-datasource-trino-3.4.3-shade.jar /tmp/dolphinscheduler-datasource-trino-3.4.3-shade.jar
COPY artifacts/dolphinscheduler-task-sql-3.4.3-shade.jar /tmp/dolphinscheduler-task-sql-3.4.3-shade.jar
COPY artifacts/postgresql-jdbc-42.7.8.jar /tmp/postgresql-jdbc-42.7.8.jar
RUN for server in api-server worker-server standalone-server master-server; do \
      cp /tmp/dolphinscheduler-datasource-trino-3.4.3-shade.jar "/opt/dolphinscheduler/$server/libs/"; \
      cp /tmp/dolphinscheduler-task-sql-3.4.3-shade.jar "/opt/dolphinscheduler/$server/libs/"; \
      cp /tmp/postgresql-jdbc-42.7.8.jar "/opt/dolphinscheduler/$server/libs/postgresql-42.4.4.jar"; \
    done && \
    rm /tmp/dolphinscheduler-datasource-trino-3.4.3-shade.jar \
       /tmp/dolphinscheduler-task-sql-3.4.3-shade.jar \
       /tmp/postgresql-jdbc-42.7.8.jar

ENV DOLPHINSCHEDULER_HOME=/opt/dolphinscheduler

WORKDIR /opt/dolphinscheduler

CMD ["/bin/bash", "/opt/dolphinscheduler/standalone-server/bin/start.sh"]
