FROM node:24-slim
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY . .
# Vite writes a bundled config next to vite.config.ts and a cache under node_modules.
# The image otherwise runs as `node`, which cannot write root-owned files.
RUN chown -R node:node /app
USER node
EXPOSE 5173
CMD ["npm", "run", "dev"]
