package com.matrix.prp;

import static com.matrix.prp.ontology.PersonalOntology.NodeType.*;
import static com.matrix.prp.ontology.PersonalOntology.Relation.*;
import static com.matrix.prp.ontology.PersonalOntology.NodeType.PERSON;
import static com.matrix.prp.ontology.PersonalOntology.Relation.DECLARES_SKILL;
import static com.matrix.prp.ontology.PersonalOntology.Relation.HAS_BACKGROUND;
import static com.matrix.prp.ontology.PersonalOntology.Relation.PREFERS;
import static com.matrix.prp.ontology.PersonalOntology.Sensitivity.RESTRICTED;
import static com.matrix.prp.ontology.PersonalOntology.Sensitivity.NORMAL;
import static com.matrix.prp.ontology.PersonalOntologyAssertionGuard.EvidenceSource.CHAT_MESSAGE;
import static com.matrix.prp.ontology.PersonalOntologyAssertionGuard.EvidenceSource.USER_INPUT;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.assertj.core.api.Assertions.assertThat;

import com.matrix.prp.ai.AiStore;
import com.matrix.prp.auth.model.UserAccount;
import com.matrix.prp.auth.repository.UserStore;
import com.matrix.prp.memory.PersonalMemoryService;
import com.matrix.prp.goals.GoalService;
import java.util.ArrayList;
import java.util.List;
import java.util.UUID;
import java.util.concurrent.Callable;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;
import java.util.concurrent.atomic.AtomicReference;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.core.ConnectionCallback;
import org.springframework.security.authentication.UsernamePasswordAuthenticationToken;
import org.springframework.security.core.context.SecurityContextHolder;
import org.springframework.test.context.ActiveProfiles;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.TransactionDefinition;
import org.springframework.transaction.support.TransactionTemplate;
import org.springframework.web.server.ResponseStatusException;

/**
 * Disposable CI MySQL 8.4 integration: verifies actual Spring transactions
 * serialize two distinct-key AI writes and competing confirmations. Not a mock.
 * Never uses production data; all fixtures have unique synthetic owners.
 */
@SpringBootTest
@ActiveProfiles("video-integration")
class PersonalOsAiConcurrencyDatabaseIT {
    @Autowired UserStore users;
    @Autowired AiStore chats;
    @Autowired JdbcTemplate jdbc;
    @Autowired PersonalMemoryService memories;
    @Autowired GoalService goals;
    @Autowired PlatformTransactionManager transactions;

    private static String key(String prefix) {
        return prefix + UUID.randomUUID().toString().replace("-", "").substring(0, 20);
    }

    private void as(UserAccount account) {
        SecurityContextHolder.getContext().setAuthentication(
            new UsernamePasswordAuthenticationToken(account.profile(), null, List.of()));
    }

    private List<Long> race(UserAccount owner, Callable<Long> first, Callable<Long> second)
            throws Exception {
        ExecutorService pool=Executors.newFixedThreadPool(2);
        CountDownLatch ready=new CountDownLatch(2);
        CountDownLatch start=new CountDownLatch(1);
        try {
            List<Future<Long>> jobs=new ArrayList<>();
            for (Callable<Long> action:List.of(first,second)) {
                jobs.add(pool.submit(() -> {
                    as(owner);
                    try {
                        ready.countDown();
                        if (!start.await(15,TimeUnit.SECONDS))
                            throw new IllegalStateException("Synthetic CI race did not start");
                        try {
                            return action.call();
                        } catch (ResponseStatusException expected) {
                            if (expected.getStatusCode()!=HttpStatus.CONFLICT) throw expected;
                            return -409L;
                        }
                    } finally {
                        SecurityContextHolder.clearContext();
                    }
                }));
            }
            assertThat(ready.await(15,TimeUnit.SECONDS)).isTrue();
            start.countDown();
            return List.of(jobs.get(0).get(40,TimeUnit.SECONDS),
                jobs.get(1).get(40,TimeUnit.SECONDS));
        } finally {
            start.countDown();
            pool.shutdownNow();
            assertThat(pool.awaitTermination(15,TimeUnit.SECONDS)).isTrue();
        }
    }

    // Establish both consistent snapshots before either request can insert.
    // GoalService joins these actual REPEATABLE READ transactions through AOP.
    private long createFromMissingSnapshot(long owner, GoalService.Create request,
                                           CountDownLatch snapshots) {
        var transaction = new TransactionTemplate(transactions);
        transaction.setIsolationLevel(TransactionDefinition.ISOLATION_REPEATABLE_READ);
        return transaction.execute(status -> {
            assertThat(jdbc.queryForObject(
                "SELECT COUNT(*) FROM prp_goals WHERE user_id=? AND request_key=?",
                Integer.class, owner, request.requestKey())).isZero();
            snapshots.countDown();
            try {
                if (!snapshots.await(15, TimeUnit.SECONDS))
                    throw new IllegalStateException("Both goal snapshots must precede insert");
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
                throw new IllegalStateException("Goal race interrupted", e);
            }
            return goals.create(request).id();
        });
    }

    @Test void concurrentGoalRetriesReturnWinnerOrPayloadConflict() throws Exception {
        String database=jdbc.execute((ConnectionCallback<String>) connection ->
            connection.getMetaData().getURL());
        if (!"true".equals(System.getenv("GITHUB_ACTIONS"))
                || !"Linux".equals(System.getenv("RUNNER_OS"))
                || database==null || !database.matches(
                    "jdbc:mysql://(localhost|127\\.0\\.0\\.1):3306/matrix_prp(\\?.*)?"))
            throw new SecurityException("DISPOSABLE_PERSONAL_OS_GOAL_MYSQL_ONLY");

        UserAccount owner=users.create(key("goal_ci_"),"Synthetic Goal Owner",
            "CI-only-irrelevant-password-hash",false);
        long id=owner.id();
        try {
            String identicalKey=key("goal_same_");
            var same=new GoalService.Create("Synthetic same goal",null,"career",
                "medium",null,null,identicalKey);
            var sameSnapshots=new CountDownLatch(2);
            var identical=race(owner,
                ()->createFromMissingSnapshot(id,same,sameSnapshots),
                ()->createFromMissingSnapshot(id,same,sameSnapshots));
            assertThat(identical.get(0)).isPositive();
            assertThat(identical.get(1)).isEqualTo(identical.get(0));
            assertThat(jdbc.queryForObject(
                "SELECT COUNT(*) FROM prp_goals WHERE user_id=? AND request_key=?",
                Integer.class,id,identicalKey)).isEqualTo(1);

            String conflictKey=key("goal_conflict_");
            var first=new GoalService.Create("Synthetic first goal",null,"career",
                "medium",null,null,conflictKey);
            var second=new GoalService.Create("Synthetic conflicting goal",null,"career",
                "medium",null,null,conflictKey);
            var conflictSnapshots=new CountDownLatch(2);
            var conflicting=race(owner,
                ()->createFromMissingSnapshot(id,first,conflictSnapshots),
                ()->createFromMissingSnapshot(id,second,conflictSnapshots));
            assertThat(conflicting).contains(-409L);
            assertThat(conflicting.stream().filter(n->n>0).count()).isEqualTo(1);
            assertThat(jdbc.queryForObject(
                "SELECT COUNT(*) FROM prp_goals WHERE user_id=? AND request_key=?",
                Integer.class,id,conflictKey)).isEqualTo(1);
        } finally {
            SecurityContextHolder.clearContext();
            jdbc.update("DELETE FROM prp_goals WHERE user_id=?",id);
            jdbc.update("DELETE FROM prp_users WHERE id=?",id);
        }
    }

    private long proposeFromMissingSnapshot(long owner, PersonalMemoryService.Proposed request,
                                           CountDownLatch snapshots) {
        var transaction = new TransactionTemplate(transactions);
        transaction.setIsolationLevel(TransactionDefinition.ISOLATION_REPEATABLE_READ);
        return transaction.execute(status -> {
            assertThat(jdbc.queryForObject(
                "SELECT COUNT(*) FROM prp_personal_assertions WHERE user_id=? AND request_key=?",
                Integer.class, owner, request.requestKey())).isZero();
            snapshots.countDown();
            try {
                if (!snapshots.await(15, TimeUnit.SECONDS))
                    throw new IllegalStateException("Both memory snapshots must precede insert");
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
                throw new IllegalStateException("Memory race interrupted", e);
            }
            return memories.propose(request).id();
        });
    }

    private PersonalMemoryService.Proposed ordinaryMemory(long owner, String value, String key) {
        return new PersonalMemoryService.Proposed(PERSON, Long.toString(owner), HAS_BACKGROUND,
            LITERAL, null, value, USER_INPUT, null, null, null, NORMAL, key);
    }

    @Test void concurrentOrdinaryMemoryRetriesReturnWinnerOrPayloadConflict() throws Exception {
        String database=jdbc.execute((ConnectionCallback<String>) connection ->
            connection.getMetaData().getURL());
        if (!"true".equals(System.getenv("GITHUB_ACTIONS"))
                || !"Linux".equals(System.getenv("RUNNER_OS"))
                || database==null || !database.matches(
                    "jdbc:mysql://(localhost|127\\.0\\.0\\.1):3306/matrix_prp(\\?.*)?"))
            throw new SecurityException("DISPOSABLE_PERSONAL_OS_MEMORY_MYSQL_ONLY");

        UserAccount owner=users.create(key("memory_ci_"),"Synthetic Memory Owner",
            "CI-only-irrelevant-password-hash",false);
        long id=owner.id();
        try {
            String identicalKey=key("memory_same_");
            var same=ordinaryMemory(id,"Synthetic same memory",identicalKey);
            var sameSnapshots=new CountDownLatch(2);
            var identical=race(owner,
                ()->proposeFromMissingSnapshot(id,same,sameSnapshots),
                ()->proposeFromMissingSnapshot(id,same,sameSnapshots));
            assertThat(identical.get(0)).isPositive();
            assertThat(identical.get(1)).isEqualTo(identical.get(0));
            assertThat(jdbc.queryForObject(
                "SELECT COUNT(*) FROM prp_personal_assertions WHERE user_id=? AND request_key=? AND status='PENDING'",
                Integer.class,id,identicalKey)).isEqualTo(1);

            String conflictKey=key("memory_conflict_");
            var first=ordinaryMemory(id,"Synthetic first memory",conflictKey);
            var second=ordinaryMemory(id,"Synthetic conflicting memory",conflictKey);
            var conflictSnapshots=new CountDownLatch(2);
            var conflicting=race(owner,
                ()->proposeFromMissingSnapshot(id,first,conflictSnapshots),
                ()->proposeFromMissingSnapshot(id,second,conflictSnapshots));
            assertThat(conflicting).contains(-409L);
            assertThat(conflicting.stream().filter(n->n>0).count()).isEqualTo(1);
            assertThat(jdbc.queryForObject(
                "SELECT COUNT(*) FROM prp_personal_assertions WHERE user_id=? AND request_key=? AND status='PENDING'",
                Integer.class,id,conflictKey)).isEqualTo(1);
        } finally {
            SecurityContextHolder.clearContext();
            jdbc.update("DELETE FROM prp_personal_assertions WHERE user_id=?",id);
            jdbc.update("DELETE FROM prp_users WHERE id=?",id);
        }
    }

    private long seedPending(long owner,String text,String key) {
        jdbc.update("""
            INSERT INTO prp_personal_assertions
            (user_id,subject_type,subject_ref,predicate,object_type,object_value,
             source_type,origin,status,sensitivity,request_key,created_at,updated_at)
            VALUES (?,'PERSON',?,'DECLARES_SKILL','LITERAL',?,
              'USER_INPUT','AI_CANDIDATE','PENDING','RESTRICTED',?,NOW(6),NOW(6))
            """,owner,Long.toString(owner),text,key);
        return jdbc.queryForObject("""
            SELECT id FROM prp_personal_assertions WHERE user_id=? AND request_key=?
            """,Long.class,owner,key);
    }

    /**
     * T-007 U06/U07: disposable real MySQL conversation/source revocation and
     * two independent synthetic principals. Never touches an existing account.
     * Not a substitute for two-session browser/provider manual acceptance.
     */
    @Test void revokedChatEvidenceRemainsManageableButNeverModelVisible()
            throws Exception {
        String database=jdbc.execute((ConnectionCallback<String>) connection ->
            connection.getMetaData().getURL());
        if (!"true".equals(System.getenv("GITHUB_ACTIONS"))
                || !"Linux".equals(System.getenv("RUNNER_OS"))
                || database==null || !database.matches(
                    "jdbc:mysql://(localhost|127\\.0\\.0\\.1):3306/matrix_prp(\\?.*)?"))
            throw new SecurityException("DISPOSABLE_PERSONAL_OS_SOURCE_MYSQL_ONLY");

        UserAccount owner=users.create(key("src_owner_"),"Synthetic Source Owner",
            "CI-only-irrelevant-password-hash",false);
        UserAccount other=users.create(key("src_other_"),"Synthetic Foreign Owner",
            "CI-only-irrelevant-password-hash",false);
        var chat=chats.create(owner.id(),"Synthetic chat source");
        String quote="I prefer concise checklists";
        long messageId=chats.append(owner.id(),chat.id(),"user",
            "Synthetic user source: "+quote+" for learning.");
        try {
            as(owner);
            var manual=memories.propose(new PersonalMemoryService.Proposed(
                PERSON,Long.toString(owner.id()),PREFERS,LITERAL,null,
                "CI-only personal preference backed by chat",CHAT_MESSAGE,
                Long.toString(messageId),null,null,NORMAL,key("normal_src_")));
            var confirmed=memories.confirm(manual.id());
            assertThat(memories.listCurrent())
                .extracting(PersonalMemoryService.Memory::id).contains(confirmed.id());
            assertThat(memories.sourcePreview(confirmed.id()).messageId())
                .isEqualTo(messageId);
            var pending=memories.proposeAiCandidate(new PersonalMemoryService.AiCandidate(
                HAS_BACKGROUND,"CI-only pending sourced background",null,null,
                RESTRICTED,key("candidate_src_"),messageId,quote));
            assertThat(pending.status()).isEqualTo("PENDING");
            assertThat(pending.sourceType()).isEqualTo(CHAT_MESSAGE);

            as(other);
            assertThat(memories.listCurrent()).isEmpty();
            assertThat(memories.listNormalHistory()).isEmpty();
            assertThat(memories.pending()).isEmpty();
            assertThatThrownBy(() -> memories.get(confirmed.id()))
                .isInstanceOf(ResponseStatusException.class)
                .satisfies(e -> assertThat(((ResponseStatusException)e).getStatusCode())
                    .isEqualTo(HttpStatus.NOT_FOUND));
            assertThatThrownBy(() -> memories.sourcePreview(confirmed.id()))
                .isInstanceOf(ResponseStatusException.class)
                .satisfies(e -> assertThat(((ResponseStatusException)e).getStatusCode())
                    .isEqualTo(HttpStatus.NOT_FOUND));
            assertThatThrownBy(() -> memories.proposeAiCandidate(
                new PersonalMemoryService.AiCandidate(HAS_BACKGROUND,
                    "CI-only foreign sourced attempt",null,null,RESTRICTED,
                    key("foreign_src_"),messageId,quote)))
                .isInstanceOf(ResponseStatusException.class)
                .satisfies(e -> assertThat(((ResponseStatusException)e).getStatusCode())
                    .isEqualTo(HttpStatus.NOT_FOUND));

            as(owner);
            // Revocation must use the same owner lock as memory confirmation.
            // This helper holds the real InnoDB row while an independent
            // transaction attempts deletion, then releases it and awaits commit.
            deleteWithOwnerLockHeld(owner,chat.id());
            assertThat(memories.listCurrent())
                .extracting(PersonalMemoryService.Memory::id)
                .doesNotContain(confirmed.id());
            assertThat(memories.listNormalHistory())
                .extracting(PersonalMemoryService.Memory::id).contains(confirmed.id());
            assertThat(memories.pending())
                .extracting(PersonalMemoryService.Memory::id).contains(pending.id());
            assertThatThrownBy(() -> memories.sourcePreview(confirmed.id()))
                .isInstanceOf(ResponseStatusException.class)
                .satisfies(e -> assertThat(((ResponseStatusException)e).getStatusCode())
                    .isEqualTo(HttpStatus.NOT_FOUND));
            assertThatThrownBy(() -> memories.confirm(pending.id()))
                .isInstanceOf(ResponseStatusException.class)
                .satisfies(e -> assertThat(((ResponseStatusException)e).getStatusCode())
                    .isEqualTo(HttpStatus.NOT_FOUND));

            memories.erase(pending.id());
            memories.erase(confirmed.id());
            assertThat(memories.listNormalHistory())
                .extracting(PersonalMemoryService.Memory::id)
                .doesNotContain(confirmed.id());
            assertThat(memories.pending())
                .extracting(PersonalMemoryService.Memory::id)
                .doesNotContain(pending.id());
        } finally {
            SecurityContextHolder.clearContext();
            jdbc.update("DELETE FROM prp_personal_assertions WHERE user_id IN (?,?)",
                owner.id(),other.id());
            jdbc.update("DELETE FROM prp_ai_messages WHERE conversation_id=?",chat.id());
            jdbc.update("DELETE FROM prp_ai_conversation_meta WHERE conversation_id=?",chat.id());
            jdbc.update("DELETE FROM prp_ai_conversations WHERE id=? AND user_id=?",
                chat.id(),owner.id());
            jdbc.update("DELETE FROM prp_users WHERE id IN (?,?)",owner.id(),other.id());
        }
    }

    private void deleteWithOwnerLockHeld(UserAccount owner,String conversationId)
            throws Exception {
        ExecutorService pool=Executors.newSingleThreadExecutor();
        CountDownLatch entered=new CountDownLatch(1);
        AtomicReference<Future<?>> deletion=new AtomicReference<>();
        try {
            var transaction=new TransactionTemplate(transactions);
            transaction.setIsolationLevel(TransactionDefinition.ISOLATION_REPEATABLE_READ);
            transaction.executeWithoutResult(status -> {
                assertThat(jdbc.queryForObject(
                    "SELECT id FROM prp_users WHERE id=? FOR UPDATE",
                    Long.class,owner.id())).isEqualTo(owner.id());
                deletion.set(pool.submit(() -> {
                    as(owner);
                    try {
                        entered.countDown();
                        chats.softDelete(owner.id(),conversationId);
                    } finally {
                        SecurityContextHolder.clearContext();
                    }
                }));
                try {
                    assertThat(entered.await(15,TimeUnit.SECONDS)).isTrue();
                    assertThatThrownBy(() -> deletion.get().get(2,TimeUnit.SECONDS))
                        .isInstanceOf(TimeoutException.class);
                } catch (InterruptedException e) {
                    Thread.currentThread().interrupt();
                    throw new IllegalStateException("Source revocation race interrupted",e);
                }
            });
            deletion.get().get(40,TimeUnit.SECONDS);
            assertThat(chats.owns(owner.id(),conversationId)).isFalse();
        } finally {
            pool.shutdownNow();
            assertThat(pool.awaitTermination(15,TimeUnit.SECONDS)).isTrue();
        }
    }

    @Test void concurrentDistinctKeysAndCompetingConfirmationsCannotBothWin()
            throws Exception {
        // The test mutates and deletes synthetic users; never run against a
        // developer or production MySQL even when pointed to a PRP database.
        String database=jdbc.execute((ConnectionCallback<String>) connection ->
            connection.getMetaData().getURL());
        if (!"true".equals(System.getenv("GITHUB_ACTIONS"))
                || !"Linux".equals(System.getenv("RUNNER_OS"))
                || database==null || !database.matches(
                    "jdbc:mysql://(localhost|127\\.0\\.0\\.1):3306/matrix_prp(\\?.*)?")) {
            throw new SecurityException("DISPOSABLE_PERSONAL_OS_CONCURRENCY_MYSQL_ONLY");
        }
        UserAccount owner=users.create(key("pos_ai_ci_"),"Synthetic Personal OS",
            "CI-only-irrelevant-password-hash",false);
        long id=owner.id();
        try {
            String k1=key("source_a_"),k2=key("source_b_");
            var outcomes=race(owner,
                ()->memories.proposeAiCandidate(new PersonalMemoryService.AiCandidate(
                    DECLARES_SKILL,"Synthetic Concurrent Java",null,null,RESTRICTED,k1)).id(),
                ()->memories.proposeAiCandidate(new PersonalMemoryService.AiCandidate(
                    DECLARES_SKILL,"SYNTHETIC CONCURRENT JAVA",null,null,RESTRICTED,k2)).id());
            assertThat(outcomes).contains(-409L);
            assertThat(outcomes.stream().filter(n->n>0).count()).isEqualTo(1);
            assertThat(jdbc.queryForObject("""
                SELECT COUNT(*) FROM prp_personal_assertions
                WHERE user_id=? AND origin='AI_CANDIDATE' AND status='PENDING'
                """,Integer.class,id)).isEqualTo(1);

            as(owner);
            long pending=outcomes.stream().filter(n->n>0).findFirst().orElseThrow();
            memories.invalidate(pending);
            SecurityContextHolder.clearContext();

            // Simulate two legacy PENDING proposals written before dedup existed.
            long first=seedPending(id,"Synthetic Historical Skill",key("historic_a_"));
            long second=seedPending(id,"synthetic historical skill",key("historic_b_"));
            var confirmations=race(owner,
                ()->memories.confirm(first).id(),
                ()->memories.confirm(second).id());
            assertThat(confirmations).contains(-409L);
            assertThat(confirmations.stream().filter(n->n>0).count()).isEqualTo(1);
            assertThat(jdbc.queryForObject("""
                SELECT COUNT(*) FROM prp_personal_assertions
                WHERE user_id=? AND predicate='DECLARES_SKILL'
                  AND status='CONFIRMED' AND object_value LIKE '%Historical Skill%'
                """,Integer.class,id)).isEqualTo(1);
        } finally {
            SecurityContextHolder.clearContext();
            jdbc.update("DELETE FROM prp_personal_assertions WHERE user_id=?",id);
            jdbc.update("DELETE FROM prp_users WHERE id=?",id);
        }
    }

    private GoalService.Goal syntheticGoal() {
        return goals.create(new GoalService.Create("Synthetic race goal",null,"career",
            "medium",null,null,key("goal_race_")));
    }
    private PersonalMemoryService.Proposed pursuit(long owner,long goal) {
        return new PersonalMemoryService.Proposed(PERSON,Long.toString(owner),PURSUES,
            GOAL,Long.toString(goal),null,USER_INPUT,null,null,null,NORMAL,key("pursuit_"));
    }
    private void disposableGoalRace() {
        String database=jdbc.execute((ConnectionCallback<String>) c->c.getMetaData().getURL());
        if (!"true".equals(System.getenv("GITHUB_ACTIONS")) || !"Linux".equals(System.getenv("RUNNER_OS"))
            || database==null || !database.matches("jdbc:mysql://(localhost|127\\.0\\.0\\.1):3306/matrix_prp(\\?.*)?"))
            throw new SecurityException("DISPOSABLE_GOAL_DELETE_MYSQL_ONLY");
    }
    private void afterDeleteFromOldSnapshot(UserAccount owner,long goal,Runnable mutation) throws Exception {
        ExecutorService pool=Executors.newSingleThreadExecutor();
        try {
            var tx=new TransactionTemplate(transactions);
            tx.setIsolationLevel(TransactionDefinition.ISOLATION_REPEATABLE_READ);
            try {
                tx.executeWithoutResult(status->{
                    assertThat(jdbc.queryForObject("SELECT deleted FROM prp_goals WHERE id=?",Integer.class,goal)).isZero();
                    try {
                        pool.submit(()->{
                            as(owner);
                            try { goals.delete(goal); }
                            finally { SecurityContextHolder.clearContext(); }
                        }).get(30,TimeUnit.SECONDS);
                    } catch(Exception e) { throw new IllegalStateException(e); }
                    mutation.run();
                });
            } catch(ResponseStatusException denied) {
                assertThat(denied.getStatusCode()).isIn(HttpStatus.NOT_FOUND,HttpStatus.CONFLICT);
            }
        } finally {
            pool.shutdownNow();
            assertThat(pool.awaitTermination(15,TimeUnit.SECONDS)).isTrue();
        }
    }
    private int liveGoalEdges(long owner,long goal) {
        String ref=Long.toString(goal);
        return jdbc.queryForObject("SELECT COUNT(*) FROM prp_personal_assertions WHERE user_id=?"
            +" AND status IN ('PENDING','CONFIRMED') AND ((subject_type='GOAL' AND subject_ref=?)"
            +" OR (object_type='GOAL' AND object_ref=?))",Integer.class,owner,ref,ref);
    }
    @Test void goalDeletionRejectsLatePendingFromOldSnapshot() throws Exception {
        disposableGoalRace();
        var owner=users.create(key("goal_delete_"),"Synthetic owner","CI-only-hash",false);
        try {
            as(owner);
            long goal=syntheticGoal().id();
            afterDeleteFromOldSnapshot(owner,goal,()->memories.propose(pursuit(owner.id(),goal)));
            assertThat(liveGoalEdges(owner.id(),goal)).as("POS_SR_01_LATE_PENDING").isZero();
        } finally {
            SecurityContextHolder.clearContext();
            jdbc.update("DELETE FROM prp_personal_assertions WHERE user_id=?",owner.id());
            jdbc.update("DELETE FROM prp_goals WHERE user_id=?",owner.id());
            jdbc.update("DELETE FROM prp_users WHERE id=?",owner.id());
        }
    }
    @Test void goalDeletionReplacementConfirmationAndRollback() throws Exception {
        disposableGoalRace();
        var owner=users.create(key("goal_lifecycle_"),"Synthetic owner","CI-only-hash",false);
        var other=users.create(key("goal_foreign_"),"Synthetic other","CI-only-hash",false);
        try {
            as(owner);
            long goal=syntheticGoal().id();
            var p=new PersonalMemoryService.Proposed(GOAL,Long.toString(goal),NEEDS_SKILL,
                LITERAL,null,"Synthetic skill",USER_INPUT,null,null,null,NORMAL,key("skill_"));
            var original=memories.confirm(memories.propose(p).id());
            var replacement=new PersonalMemoryService.Proposed(GOAL,Long.toString(goal),NEEDS_SKILL,
                LITERAL,null,"New synthetic skill",USER_INPUT,null,null,null,NORMAL,key("replace_"));
            afterDeleteFromOldSnapshot(owner,goal,()->memories.proposeReplacement(original.id(),replacement));
            assertThat(liveGoalEdges(owner.id(),goal)).isZero();
            long next=syntheticGoal().id();
            var pending=memories.propose(pursuit(owner.id(),next));
            as(other);
            assertThatThrownBy(()->memories.confirm(pending.id())).isInstanceOf(ResponseStatusException.class);
            assertThatThrownBy(()->goals.delete(next)).isInstanceOf(ResponseStatusException.class);
            as(owner);
            var tx=new TransactionTemplate(transactions);
            tx.executeWithoutResult(status->{goals.delete(next);status.setRollbackOnly();});
            assertThat(liveGoalEdges(owner.id(),next)).isEqualTo(1);
            assertThat(goals.get(next).id()).isEqualTo(next);
            afterDeleteFromOldSnapshot(owner,next,()->memories.confirm(pending.id()));
            assertThat(liveGoalEdges(owner.id(),next)).isZero();
            assertThat(memories.get(pending.id()).status()).isEqualTo("INVALID");
        } finally {
            SecurityContextHolder.clearContext();
            jdbc.update("UPDATE prp_personal_assertions SET supersedes_id=NULL WHERE user_id=?",owner.id());
            jdbc.update("DELETE FROM prp_personal_assertions WHERE user_id IN (?,?)",owner.id(),other.id());
            jdbc.update("DELETE FROM prp_goals WHERE user_id IN (?,?)",owner.id(),other.id());
            jdbc.update("DELETE FROM prp_users WHERE id IN (?,?)",owner.id(),other.id());
        }
    }

    @Test void allFiveGoalRelationsRejectLateProposalAndInvalidateExisting() throws Exception {
        disposableGoalRace();
        var owner=users.create(key("goal_shapes_"),"Synthetic owner","CI-only-hash",false);
        long id=owner.id();
        try {
            as(owner);
            jdbc.update("INSERT INTO prp_tasks(user_id,module_code,title,description,created_at,updated_at) VALUES (?,'career','CI task','',NOW(6),NOW(6))",id);
            jdbc.update("INSERT INTO prp_reviews(user_id,review_type,module_code,title,summary,highlights,problems,next_actions,period_start,period_end,created_at,updated_at) VALUES (?,'weekly','career','CI review','','','','',CURRENT_DATE(),CURRENT_DATE(),NOW(6),NOW(6))",id);
            jdbc.update("INSERT INTO prp_records(user_id,module_code,title,content,record_date,created_at,updated_at) VALUES (?,'career','CI record','',CURRENT_DATE(),NOW(6),NOW(6))",id);
            String task=jdbc.queryForObject("SELECT id FROM prp_tasks WHERE user_id=?",String.class,id);
            String review=jdbc.queryForObject("SELECT id FROM prp_reviews WHERE user_id=?",String.class,id);
            String record=jdbc.queryForObject("SELECT id FROM prp_records WHERE user_id=?",String.class,id);
            for (var relation:List.of(PURSUES,ADVANCES,EVALUATES,NEEDS_SKILL,USES_RESOURCE_RECORD)) {
                long goal=syntheticGoal().id();
                String g=Long.toString(goal);
                String subject=switch(relation) {case PURSUES->Long.toString(id);case ADVANCES->task;case EVALUATES->review;default->g;};
                String object=switch(relation) {case NEEDS_SKILL->null;case USES_RESOURCE_RECORD->record;default->g;};
                var p=new PersonalMemoryService.Proposed(relation.subjectType(),subject,relation,
                    relation.objectType(),object,relation==NEEDS_SKILL?"CI skill":null,
                    USER_INPUT,null,null,null,NORMAL,key("shape_"));
                var pending=memories.propose(p);
                assertThat(memories.propose(p).id()).isEqualTo(pending.id());
                memories.confirm(pending.id());
                var late=new PersonalMemoryService.Proposed(p.subjectType(),p.subjectRef(),p.predicate(),
                    p.objectType(),p.objectRef(),p.objectValue(),p.sourceType(),p.sourceRef(),
                    p.validFrom(),p.validTo(),p.sensitivity(),key("late_shape_"));
                afterDeleteFromOldSnapshot(owner,goal,()->memories.propose(late));
                assertThat(liveGoalEdges(id,goal)).as(relation.name()).isZero();
                assertThat(memories.get(pending.id()).status()).isEqualTo("INVALID");
            }
        } finally {
            SecurityContextHolder.clearContext();
            jdbc.update("DELETE FROM prp_personal_assertions WHERE user_id=?",id);
            jdbc.update("DELETE FROM prp_goals WHERE user_id=?",id);
            jdbc.update("DELETE FROM prp_tasks WHERE user_id=?",id);
            jdbc.update("DELETE FROM prp_reviews WHERE user_id=?",id);
            jdbc.update("DELETE FROM prp_records WHERE user_id=?",id);
            jdbc.update("DELETE FROM prp_users WHERE id=?",id);
        }
    }
}
