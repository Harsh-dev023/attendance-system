FROM node:20-alpine AS build
WORKDIR /app
COPY package*.json ./
RUN npm ci
COPY . .
RUN npm run build

FROM nginx:1.27-alpine
# nginx's image substitutes ${BACKEND_HOST} in templates at start-up.
COPY nginx.conf /etc/nginx/templates/default.conf.template
COPY security-headers.conf /etc/nginx/snippets/security-headers.conf
ENV BACKEND_HOST=backend NGINX_ENVSUBST_FILTER=BACKEND_HOST
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 80
