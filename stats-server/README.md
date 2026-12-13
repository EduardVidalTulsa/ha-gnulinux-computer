# Receiver for the optional usage report

`server.py` (Python standard library + SQLite) listens on 127.0.0.1:8099 behind nginx
(`stats.lestudi.com.conf`, no access log, rate limited) and runs as the systemd unit
`glc-stats.service`. It validates every field, stores one row per random id and serves
the aggregate counts. It never sees or stores IP addresses.
