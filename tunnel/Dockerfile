FROM golang:1.26-alpine AS build
RUN CGO_ENABLED=0 go install -trimpath github.com/windtf/wireproxy/cmd/wireproxy@v1.1.2

FROM alpine:3.22
RUN apk add --no-cache socat && adduser -D -u 10001 tunnel && mkdir /vpn && chown 10001 /vpn
COPY --from=build /go/bin/wireproxy /usr/local/bin/wireproxy
COPY entrypoint.sh /entrypoint.sh
USER 10001
ENTRYPOINT ["/entrypoint.sh"]
