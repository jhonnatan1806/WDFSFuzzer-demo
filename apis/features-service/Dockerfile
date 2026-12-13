# features-service del EMB (WebFuzzing/Dataset v4.3.0), sin JaCoCo ni proxy.
# El jar se genera con scripts/build_emb.sh.
FROM amazoncorretto:8-alpine-jdk@sha256:556491ad849ff1a6051031146a81eab5b41b7257eba1a43a126884f746c2da23
COPY dist/features-service-sut.jar /app.jar
ENTRYPOINT ["java",   "-Dspring.datasource.url=jdbc:h2:mem:testdb",   "-Dspring.jpa.database-platform=org.hibernate.dialect.H2Dialect",   "-Dspring.datasource.username=sa", "-Dspring.datasource.password=",   "-jar", "/app.jar", "--server.port=8080"]
