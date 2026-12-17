# AntV MCP Server Chart — streamable HTTP transport for NexTrip chart_analyst
FROM node:lts

WORKDIR /app

RUN npm install -g @antv/mcp-server-chart

# Bind on all interfaces so other compose services can reach the MCP endpoint.
CMD ["mcp-server-chart", "--transport", "streamable", "--host", "0.0.0.0", "--port", "1122"]
