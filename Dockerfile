# ---- Giai đoạn 1: build ra file jar ----
FROM maven:3.9-eclipse-temurin-21@sha256:99e61abcff91a9b1333463bd8451fb18495d6eba9250ac66a338b518f8278320 AS build
WORKDIR /app

# Copy pom.xml trước để Docker cache phần tải thư viện; sửa code không phải tải lại
COPY pom.xml .
RUN mvn -B -q dependency:go-offline

COPY src/main ./src/main
# Test chạy riêng bằng "mvn test" (test CSDL dùng Testcontainers, cần Docker nên không chạy trong lúc build image)
RUN mvn -B -q package -Dmaven.test.skip=true

# ---- Giai đoạn 2: image chạy, chỉ có JRE + jar ----
FROM eclipse-temurin:21-jre-alpine@sha256:5d7689f47d670aca766b9503a70bccc2d73b4eb9221ae8f714ae958313c4ce70
WORKDIR /app

# Không chạy app bằng root
RUN addgroup -S -g 10001 app && adduser -S -u 10001 -G app app
USER 10001:10001

COPY --from=build /app/target/*.jar app.jar

EXPOSE 8080
ENV JAVA_TOOL_OPTIONS="-XX:MaxRAMPercentage=70 -XX:+ExitOnOutOfMemoryError"
ENTRYPOINT ["java", "-jar", "app.jar"]
