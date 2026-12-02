# pg_dump must be the same major version as the database or newer: an older one refuses to
# run. The Neon project is on Postgres 18; if it is ever upgraded, raise this number with it.
ARG POSTGRES_MAJOR=18
FROM postgres:${POSTGRES_MAJOR}-alpine
RUN apk add --no-cache age
COPY ops/backup.sh /usr/local/bin/backup.sh
RUN chmod 0755 /usr/local/bin/backup.sh \
    && mkdir /backups && chown postgres:postgres /backups
USER postgres
VOLUME /backups
ENTRYPOINT ["/usr/local/bin/backup.sh"]
