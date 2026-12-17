FROM node:24-alpine AS base

WORKDIR /app
COPY package*.json ./
RUN npm ci

# ── Production build ───────────────────────────────────────────────────────
FROM base AS builder

COPY . .
RUN npm run build

FROM nginx:alpine AS production

COPY --from=builder /app/dist/frontend/browser /usr/share/nginx/html
COPY nginx.conf /etc/nginx/conf.d/default.conf

EXPOSE 80

CMD ["nginx", "-g", "daemon off;"]

# ── Development stage (ng serve) ──────────────────────────────────────────
FROM base AS development

COPY . .
EXPOSE 4200

CMD ["npx", "ng", "serve", "--host", "0.0.0.0", "--port", "4200", "--allowed-hosts"]
