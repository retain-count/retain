FROM node:22-alpine
WORKDIR /app
COPY mcp /app/mcp
USER node
ENTRYPOINT ["node", "/app/mcp/bin/retain-mcp.mjs"]
