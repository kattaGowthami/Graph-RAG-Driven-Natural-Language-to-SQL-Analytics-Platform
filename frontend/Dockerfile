# Frontend image: the React app built to static files and served by nginx.
# Build:  docker build -t nl2sql-frontend ./frontend
# Run:    docker run -p 3000:8080 -e BACKEND_URL=http://host.docker.internal:8000 nl2sql-frontend
# nginx forwards /api/* to $BACKEND_URL, so the browser only ever talks to one address.

# ---- stage 1: build ----
FROM node:22-alpine AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
# Optional: bake in a backend address for hosting the UI without nginx (e.g. a static site host).
ARG VITE_API_BASE=""
ENV VITE_API_BASE=$VITE_API_BASE
RUN npm run build

# ---- stage 2: serve ----
FROM nginx:1.27-alpine
# The official nginx image fills ${PORT} and ${BACKEND_URL} into this template at start-up.
COPY nginx/default.conf.template /etc/nginx/templates/default.conf.template
COPY --from=build /app/dist /usr/share/nginx/html
ENV PORT=8080 \
    BACKEND_URL=http://backend:8000
EXPOSE 8080
