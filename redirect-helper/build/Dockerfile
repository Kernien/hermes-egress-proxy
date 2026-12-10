# Build container: cross-compiles the Hermes redirect helper for Windows.
# No CGo is required.
FROM golang:1.22-bookworm

WORKDIR /src
COPY . .

RUN go mod tidy
RUN GOOS=windows GOARCH=amd64 CGO_ENABLED=0 \
    go build -ldflags="-s -w" \
    -o /out/hermes-redirect.exe ./cmd/hermes-redirect
