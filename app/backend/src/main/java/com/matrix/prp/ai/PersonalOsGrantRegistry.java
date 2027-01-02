package com.matrix.prp.ai;

import java.util.HashMap;
import java.util.Map;
import java.util.Objects;
import java.util.concurrent.Executors;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.TimeUnit;
import java.util.function.LongSupplier;
import java.util.function.ToLongFunction;

/** Node-local consent state; capacity and phase transitions share one lock.
 * Owner/model validation remains in the caller, outside this short lock.
 */
final class PersonalOsGrantRegistry<G> implements AutoCloseable {
    private record Entry<T>(T grant, boolean approved) {}
    private final Map<String, Entry<G>> entries = new HashMap<>();
    private final int capacity;
    private final int ownerCapacity;
    private final ToLongFunction<G> owner;
    private final ToLongFunction<G> expiry;
    private final LongSupplier clock;
    private ScheduledExecutorService cleanup;
    private boolean closed;

    PersonalOsGrantRegistry(int capacity, int ownerCapacity, ToLongFunction<G> owner,
                            ToLongFunction<G> expiry, LongSupplier clock) {
        if (capacity < 1 || ownerCapacity < 1 || ownerCapacity > capacity)
            throw new IllegalArgumentException("Invalid capacity");
        this.capacity = capacity;
        this.ownerCapacity = ownerCapacity;
        this.owner = Objects.requireNonNull(owner);
        this.expiry = Objects.requireNonNull(expiry);
        this.clock = Objects.requireNonNull(clock);
    }

    synchronized boolean putPreview(String token, G grant) {
        long now = clock.getAsLong();
        purgeAt(now);
        if (closed || expiry.applyAsLong(grant) <= now || entries.size() >= capacity
                || entries.containsKey(token)) return false;
        long ownerId = owner.applyAsLong(grant);
        // Count both phases under the existing lock; derive occupancy from entries.
        if (entries.values().stream().filter(e -> owner.applyAsLong(e.grant()) == ownerId)
                .limit(ownerCapacity).count() >= ownerCapacity) return false;
        entries.put(token, new Entry<>(grant, false));
        return true;
    }

    synchronized G peek(String token, boolean approved) {
        Entry<G> entry = entries.get(token);
        if (closed || entry == null || entry.approved() != approved) return null;
        if (expiry.applyAsLong(entry.grant()) <= clock.getAsLong()) {
            entries.remove(token);
            return null;
        }
        return entry.grant();
    }

    synchronized boolean approve(String preview, String token, G expected) {
        if (expected == null || peek(preview, false) != expected || entries.containsKey(token))
            return false;
        entries.remove(preview);
        entries.put(token, new Entry<>(expected, true));
        return true;
    }

    synchronized boolean consume(String token, G expected) {
        if (expected == null || peek(token, true) != expected) return false;
        entries.remove(token);
        return true;
    }

    synchronized void purgeExpired() { purgeAt(clock.getAsLong()); }
    private void purgeAt(long now) {
        entries.values().removeIf(e -> expiry.applyAsLong(e.grant()) <= now);
    }
    synchronized int size() { return entries.size(); }

    synchronized void startCleanup(long intervalMillis) {
        if (closed || cleanup != null || intervalMillis < 1)
            throw new IllegalStateException("Invalid cleanup lifecycle");
        cleanup = Executors.newSingleThreadScheduledExecutor(task -> {
            Thread thread = new Thread(task, "prp-personal-os-grant-cleanup");
            thread.setDaemon(true);
            return thread;
        });
        cleanup.scheduleWithFixedDelay(this::purgeExpired, intervalMillis, intervalMillis,
            TimeUnit.MILLISECONDS);
    }

    @Override public synchronized void close() {
        closed = true;
        if (cleanup != null) cleanup.shutdownNow();
        entries.clear();
    }
}
