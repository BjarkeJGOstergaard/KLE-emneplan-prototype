# Frontend image — Vue 3 + Vite build stage, then nginx serving the static bundle.
FROM node:22-alpine AS build

WORKDIR /app

# Copy manifests first so npm install is cached across source-only changes.
COPY package.json ./
RUN npm install

COPY . .
RUN npm run build


FROM nginx:alpine

# SPA fallback + /api proxy to the backend service.
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html

EXPOSE 8080
