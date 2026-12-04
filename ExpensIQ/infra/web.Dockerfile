# ExpensIQ web client image.
# Build context: ExpensIQ/  (dockerfile: infra/web.Dockerfile) — the project root
# is the context so both frontend sources and infra/nginx.conf are available.

FROM node:22-alpine AS deps
WORKDIR /app
COPY frontend/package.json ./
# No lockfile is committed yet (dependencies were not installed in Phase 3).
# `npm install` is used until `npm ci` becomes possible with a committed lockfile.
RUN npm install

FROM deps AS dev
COPY frontend/ ./
EXPOSE 5173
CMD ["npm", "run", "dev", "--", "--host", "0.0.0.0", "--port", "5173"]

FROM deps AS build
COPY frontend/ ./
RUN npm run build

FROM nginx:1.27-alpine AS prod
COPY infra/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 80
