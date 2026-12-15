# Setting up behind a TLS-inspecting proxy

Moved to the wiki: [Behind a proxy](docs/versions/2.x/docs/Behind-A-Proxy.md). In short, `mise run configure --proxy[=URL] [--ca-cert=FILE]` checks the proxy and the CA and sets up the machine side, before `mise run setup`.
