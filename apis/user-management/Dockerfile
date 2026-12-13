# user-management del EMB (WebFuzzing/Dataset v4.3.0), sin JaCoCo ni proxy.
# El jar se genera con scripts/build_emb.sh.
FROM amazoncorretto:8-alpine-jdk@sha256:556491ad849ff1a6051031146a81eab5b41b7257eba1a43a126884f746c2da23
COPY dist/user-management-sut.jar /app.jar
ENTRYPOINT ["java", "-jar", "/app.jar", "--server.port=8080", \
  "--spring.datasource.url=jdbc:mysql://db:3306/users?useSSL=false&allowPublicKeyRetrieval=true"]
