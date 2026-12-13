# The LogLens frontend image, built in two stages.
# Build:  docker build -t loglens-frontend ./frontend

# --- Stage 1: build the site with Node. This stage is thrown away afterwards. ---
FROM node:22-alpine AS build
WORKDIR /app

# Install the packages first, so Docker can reuse this step when only the code changed.
COPY package.json package-lock.json ./
RUN npm ci

COPY . .
RUN npm run build

# --- Stage 2: serve only the finished files with nginx (runs as a normal user, port 8080). ---
FROM nginxinc/nginx-unprivileged:1.27-alpine
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 8080