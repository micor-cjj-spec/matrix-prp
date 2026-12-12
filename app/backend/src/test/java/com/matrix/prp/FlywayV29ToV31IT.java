package com.matrix.prp;

import static org.assertj.core.api.Assertions.assertThat;

import java.sql.DriverManager;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import org.flywaydb.core.Flyway;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.condition.EnabledIfEnvironmentVariable;

/**
 * Reuses the historical #206 synthetic fixture/fingerprint contract on a new
 * CI-only schema. The fixed V28->V29 test and its dedicated job remain unchanged.
 * This is not a production restore, compatibility certification or release gate.
 */
@EnabledIfEnvironmentVariable(named = "MATRIX_PRP_FLYWAY_V29_V31_URL", matches = "jdbc:mysql:.+")
class FlywayV29ToV31IT {
    private static final String DATABASE_URL =
            "jdbc:mysql://127.0.0.1:3306/matrix_prp_flyway_v29_v31?useSSL=false";
    private final FlywayV28ToV29IT fixture = new FlywayV28ToV29IT();

    private void guard(String url) {
        assertThat(url).as("one disposable CI-only database").isEqualTo(DATABASE_URL);
        assertThat(System.getenv("GITHUB_ACTIONS")).isEqualTo("true");
        assertThat(System.getenv("RUNNER_OS")).isEqualTo("Linux");
        assertThat(System.getenv("MATRIX_PRP_FLYWAY_DB_USER")).isEqualTo("matrix_prp");
        assertThat(System.getenv("MATRIX_PRP_FLYWAY_DB_PASSWORD")).isEqualTo("ci-app-password");
    }

    private List<List<String>> rows(String url, String query) throws Exception {
        try (var c = DriverManager.getConnection(url, System.getenv("MATRIX_PRP_FLYWAY_DB_USER"),
                System.getenv("MATRIX_PRP_FLYWAY_DB_PASSWORD"));
             var stmt = c.prepareStatement(query); var rs = stmt.executeQuery()) {
            List<List<String>> result = new ArrayList<>();
            while (rs.next()) {
                List<String> row = new ArrayList<>();
                for (int i = 1; i <= rs.getMetaData().getColumnCount(); i++) {
                    row.add(rs.getString(i));
                }
                result.add(row);
            }
            return result;
        }
    }

    @Test
    void populatedV29MigratesToV31WithoutChangingOriginalBusinessRows() throws Exception {
        String url = System.getenv("MATRIX_PRP_FLYWAY_V29_V31_URL");
        guard(url);
        assertThat(fixture.count(url, "SELECT COUNT(*) FROM information_schema.tables "
                + "WHERE table_schema=DATABASE()")).isZero();

        Flyway v29 = fixture.flyway(url, "29");
        assertThat(v29.migrate().migrationsExecuted).isEqualTo(29);
        assertThat(v29.validateWithResult().validationSuccessful).isTrue();
        fixture.populateSyntheticV28(url);
        fixture.insert(url, "INSERT INTO prp_mcp_oidc_link_flows "
                + "(state_hash,user_id,code_verifier,oidc_nonce,expires_at) "
                + "VALUES(?,?,?,?,DATE_ADD(NOW(),INTERVAL 10 MINUTE))",
                "b".repeat(64), 928001L, "ci-only-pkce-verifier", "ci-only-nonce");
        // Preserve the eight original #206 fingerprints and extend to V29 history/flow.
        Map<String, String> prior = fixture.preservedFingerprints(url);
        assertThat(prior).containsKeys("owners", "tasks", "finance", "grants",
                "leases", "links", "tickets", "history").hasSize(8);
        String historyQuery = "SELECT installed_rank,version,script,checksum,success "
                + "FROM flyway_schema_history WHERE installed_rank<=29 ORDER BY installed_rank";
        String flowQuery = "SELECT * FROM prp_mcp_oidc_link_flows ORDER BY state_hash";
        var history = rows(url, historyQuery);
        var flows = rows(url, flowQuery);
        assertThat(history).hasSize(29);
        assertThat(flows).hasSize(1);
        long beforeTables = fixture.count(url, "SELECT COUNT(*) FROM information_schema.tables "
                + "WHERE table_schema=DATABASE() AND table_type='BASE TABLE'");
        String newTables = "SELECT COUNT(*) FROM information_schema.tables "
                + "WHERE table_schema=DATABASE() AND table_name IN "
                + "('prp_wellness_meal_analyses','prp_wellness_meal_item_nutrients',"
                + "'prp_goals','prp_personal_assertions')";
        assertThat(fixture.count(url, newTables)).isZero();

        Flyway v31 = fixture.flyway(url, "31");
        assertThat(v31.info().pending()).hasSize(2);
        assertThat(v31.migrate().migrationsExecuted).isEqualTo(2);
        assertThat(v31.validateWithResult().validationSuccessful).isTrue();
        assertThat(fixture.count(url, "SELECT COUNT(*) FROM flyway_schema_history")).isEqualTo(31);
        assertThat(fixture.count(url, "SELECT COUNT(*) FROM flyway_schema_history WHERE version='30' "
                + "AND script='V30__wellness_analysis_details.sql' AND success=1")).isEqualTo(1);
        assertThat(fixture.count(url, "SELECT COUNT(*) FROM flyway_schema_history WHERE version='31' "
                + "AND script='V31__personal_os_goals_and_assertions.sql' AND success=1")).isEqualTo(1);
        assertThat(fixture.count(url, "SELECT COUNT(*) FROM information_schema.tables "
                + "WHERE table_schema=DATABASE() AND table_type='BASE TABLE'")).isEqualTo(beforeTables + 4);
        assertThat(fixture.count(url, newTables)).isEqualTo(4);
        for (String table : List.of("prp_goals", "prp_personal_assertions",
                "prp_wellness_meal_analyses", "prp_wellness_meal_item_nutrients")) {
            assertThat(fixture.count(url, "SELECT COUNT(*) FROM " + table)).isZero();
        }
        assertThat(fixture.preservedFingerprints(url)).containsExactlyInAnyOrderEntriesOf(prior);
        assertThat(rows(url, historyQuery)).isEqualTo(history);
        assertThat(rows(url, flowQuery)).isEqualTo(flows);
        assertThat(v31.migrate().migrationsExecuted).isZero();
        assertThat(fixture.count(url, "SELECT COUNT(*) FROM flyway_schema_history")).isEqualTo(31);
        assertThat(fixture.preservedFingerprints(url)).containsExactlyInAnyOrderEntriesOf(prior);
        assertThat(rows(url, historyQuery)).isEqualTo(history);
        assertThat(rows(url, flowQuery)).isEqualTo(flows);
        System.out.println("CI_SYNTHETIC_POPULATED_V29_TO_V31_BOTH_CREATE_EMPTY_DATA_PRESERVATION=PASS");
        System.out.println("NO_LIVE_V2_OR_PRODUCTION_DATABASE_ACCESSED=YES");
        System.out.println("G0_B2_RELEASE_PERMITTED=NO");
    }
}
