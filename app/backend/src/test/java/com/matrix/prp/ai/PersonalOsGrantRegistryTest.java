package com.matrix.prp.ai;

import static org.junit.jupiter.api.Assertions.*;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicLong;
import org.junit.jupiter.api.Test;

class PersonalOsGrantRegistryTest {
    record Grant(long owner, long expires) {
        Grant(long expires) { this(7, expires); }
    }
    final AtomicLong now = new AtomicLong(100);
    PersonalOsGrantRegistry<Grant> registry(int capacity) {
        return new PersonalOsGrantRegistry<>(capacity, Math.min(64,capacity), Grant::owner, Grant::expires, now::get);
    }

    @Test void concurrentPreviewsCannotExceedCapacity() throws Exception {
        try (var grants=registry(1024)) {
            for(int i=0;i<1023;i++) assertTrue(grants.putPreview("seed-"+i,new Grant(i+100,200)));
            var ready=new CountDownLatch(2);
            var start=new CountDownLatch(1);
            var pool=Executors.newFixedThreadPool(2);
            try {
                var a=pool.submit(() -> {ready.countDown(); assertTrue(start.await(5,TimeUnit.SECONDS));
                    return grants.putPreview("a",new Grant(200));});
                var b=pool.submit(() -> {ready.countDown(); assertTrue(start.await(5,TimeUnit.SECONDS));
                    return grants.putPreview("b",new Grant(200));});
                assertTrue(ready.await(5,TimeUnit.SECONDS));
                start.countDown();
                assertNotEquals(a.get(5,TimeUnit.SECONDS),b.get(5,TimeUnit.SECONDS));
                assertEquals(1024,grants.size());
            } finally {start.countDown();pool.shutdownNow();}
        }
    }

    @Test void ownerCapPreservesOtherOwnersAndCountsApprovedUntilExpiry() {
        try(var grants=registry(1024)) {
            var first=new Grant(7,200);
            assertTrue(grants.putPreview("first",first));
            for(int i=1;i<64;i++) assertTrue(grants.putPreview("seed-"+i,new Grant(7,200)));
            assertTrue(grants.approve("first","approved",first));
            assertFalse(grants.putPreview("overflow",new Grant(7,300)));
            assertTrue(grants.putPreview("other",new Grant(8,300)));
            assertTrue(grants.consume("approved",first));
            assertTrue(grants.putPreview("replacement",new Grant(7,200)));
            now.set(200);
            assertTrue(grants.putPreview("after-expiry",new Grant(7,300)));
            assertEquals(2,grants.size());
        }
    }

    @Test void confirmationRetainsSlotAndOriginalDeadline() {
        try(var grants=registry(1)){
            var g=new Grant(200);
            assertTrue(grants.putPreview("p",g));
            assertTrue(grants.approve("p","a",g));
            assertFalse(grants.putPreview("p2",new Grant(300)));
            assertNull(grants.peek("p",false));
            assertSame(g,grants.peek("a",true));
            now.set(200);
            assertFalse(grants.consume("a",g));
            assertEquals(0,grants.size());
        }
    }

    @Test void wrongExpectedGrantDoesNotConsumeAndReplayFails() {
        try(var grants=registry(1)){
            var g=new Grant(200);
            assertTrue(grants.putPreview("p",g));
            assertFalse(grants.approve("p","a",new Grant(200)));
            assertTrue(grants.approve("p","a",g));
            assertFalse(grants.consume("a",new Grant(200)));
            assertTrue(grants.consume("a",g));
            assertFalse(grants.consume("a",g));
        }
    }

    @Test void expiredReviewAndApprovalArePurgedWithoutNewPreview() throws Exception {
        try(var grants=registry(2)){
            var g=new Grant(200);
            assertTrue(grants.putPreview("p",g));
            assertTrue(grants.putPreview("q",g));
            assertTrue(grants.approve("q","a",g));
            grants.startCleanup(10);
            now.set(200);
            long deadline=System.nanoTime()+TimeUnit.SECONDS.toNanos(3);
            while(grants.size()!=0 && System.nanoTime()<deadline) Thread.sleep(10);
            assertEquals(0,grants.size());
        }
    }

    @Test void closeClearsAndPreventsReinsertion() {
        var grants=registry(1);
        assertTrue(grants.putPreview("p",new Grant(200)));
        grants.close();
        assertEquals(0,grants.size());
        assertFalse(grants.putPreview("q",new Grant(200)));
        assertThrows(IllegalStateException.class,()->grants.startCleanup(10));
    }
}
