package com.diagramio.e2e;

import static org.assertj.core.api.Assertions.assertThat;

import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.time.Duration;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;

class RequestBodyLimitE2eTest extends E2eTestBase {
    private static final int LIMIT = 2112 * 1024;
    private static final String LOGIN = API + "/auth/login";
    private static final HttpClient HTTP = HttpClient.newBuilder().version(HttpClient.Version.HTTP_1_1).build();

    @ParameterizedTest
    @ValueSource(booleans = {false, true})
    void rejectsOneExcessByteEvenAfterCompleteJson(boolean chunked) throws Exception {
        Res response = login("{}" + " ".repeat(LIMIT - 1), chunked);
        assertError(response, 413);
        assertThat(response.header("Content-Type")).startsWith("application/json");
        assertThat(response.json().path("path").asText()).isEqualTo(LOGIN);
        assertThat(response.json().path("error").asText()).isEqualTo("Payload Too Large");
        assertThat(response.json().path("message").asText()).contains(String.valueOf(LIMIT));
    }

    @ParameterizedTest
    @ValueSource(booleans = {false, true})
    void acceptsValidCredentialsAtExactLimit(boolean chunked) throws Exception {
        String username = "u" + uniq();
        String email = username + "@e2e.test";
        assertStatus(register(username, email, PASSWORD), 201);
        String json = obj("email", email, "password", PASSWORD).toString();
        assertStatus(login(" ".repeat(LIMIT - json.length()) + json, chunked), 200);
    }

    @Test
    void acceptsTwoMiBOfDiagramDataPlusMetadata() {
        Actor actor = registerAndLogin();
        var diagram = createDiagram(actor, "UML");
        String label = "x".repeat(2 * 1024 * 1024 - "{\"nodes\":[\"\"],\"edges\":[]}".length());
        var data = parse("{\"nodes\":[\"" + label + "\"],\"edges\":[]}");
        Res response = updateDiagram(actor, diagram.path("id").asText(), "Sơ đồ", "UML",
                diagram.path("version").asInt(), data, false);
        assertStatus(response, 200);
    }

    @Test
    void rejectsDeepJsonBeforeUpdatingDiagram() {
        Actor actor = registerAndLogin();
        var diagram = createDiagram(actor, "UML");
        String id = diagram.path("id").asText();
        String nested = "[".repeat(129) + "]".repeat(129);
        Res response = put(API + "/diagrams/" + id).as(actor).rawJson("""
                {"title":"deep","diagramType":"UML","version":%d,"data":{"nodes":%s,"edges":[]}}
                """.formatted(diagram.path("version").asInt(), nested)).send();
        assertError(response, 400);
        assertThat(getDiagram(actor, id).path("version")).isEqualTo(diagram.path("version"));
    }

    private Res login(String body, boolean chunked) throws Exception {
        var publisher = HttpRequest.BodyPublishers.ofString(body);
        var request = HttpRequest.newBuilder(URI.create("http://localhost:" + port + LOGIN + "?probe=1"))
                .timeout(Duration.ofSeconds(30))
                .header("Content-Type", "application/json")
                .expectContinue(true)
                .POST(chunked ? HttpRequest.BodyPublishers.fromPublisher(publisher) : publisher)
                .build();
        var result = HTTP.send(request, HttpResponse.BodyHandlers.ofString());
        return new Res(result.statusCode(), result);
    }
}
