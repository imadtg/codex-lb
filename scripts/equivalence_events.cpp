// Offline workload only. Selector rows are supplied by the production Python
// function. One clock tick represents an hour. Outstanding requests race with
// new selections, account updates and window expiry on that shared clock.
#include <algorithm>
#include <array>
#include <cstdint>
#include <iostream>
#include <random>
#include <vector>

using Count = std::uint64_t;
constexpr int radix = 11; // order matches STATES in audit_equivalence
struct Row {
    int selected = -1;
    Count visits = 0;
};
struct Turn {
    int account = -1;
    Count generation = 0;
    int remaining = 0;
    int failure = 0;
};
struct Session {
    Turn pending;
    int owner = -1;
};
int main() {
    Count seed, turns, samples;
    int n, m;
    if (!(std::cin >> seed >> turns >> samples >> n >> m) || n <= 0 || m <= 0 || !samples || samples > turns)
        return 2;
    std::vector<std::array<int, 2>> shapes(n);
    for (auto &s : shapes) std::cin >> s[0] >> s[1];
    std::vector<int> widths(m);
    for (auto &w : widths) {
        std::cin >> w;
        if (w != 1 && w != 2 && w != 4) return 2;
    }
    std::array<std::vector<Row>, 5> tables;
    for (int w : {1, 2, 4}) {
        int size = 1;
        for (int i = 0; i < w; ++i) size *= radix;
        tables[w].resize(size);
        for (auto &r : tables[w])
            if (!(std::cin >> r.selected) || r.selected < -1 || r.selected >= w) return 2;
    }
    std::mt19937_64 rng(seed);
    std::array<int, radix> tick;
    for (auto &next : tick)
        if (!(std::cin >> next) || next < 0 || next >= radix) return 2;
    int timing_count;
    if (!(std::cin >> timing_count) || timing_count < 0) return 2;
    struct Timing { int gap, duration, rank; };
    std::vector<Timing> timing(timing_count);
    for (auto &t : timing)
        if (!(std::cin >> t.gap >> t.duration >> t.rank) || t.gap < 0 || t.gap > 604800 ||
            t.duration < 0 || t.duration > 86400 || t.rank < 0 || t.rank > 8) return 2;
    int churn;
    if (!(std::cin >> churn) || (churn != 0 && churn != 1)) return 2;
    // Separate environment stream. Sampling a credential change must not change
    // the clock or select a different history for the next user event.
    std::mt19937_64 environment(seed ^ 0x58ADF02AULL);
    Count transitions = 0, in_flight = 0;
    std::array<int, 4> state{};
    std::array<Count, 4> generation{};
    int seconds = 0;
    std::array<Session, 8> sessions{};
    Count clock = 0, overlap = 0, stale = 0, complete = 0, refused = 0, stopped = 0;
    Count moves = 0, sample = 0, accepted_failure = 0;
    int w = 0;
    // Always keep the first occurrence of rare combinations as well as the
    // regularly sampled turns. These witnesses do not affect the random stream.
    bool seen[5][2][2][6] = {};
    std::vector<Count> frequencies(n);
    auto update = [&](int i, int value) {
        if (state[i] != value) {
            state[i] = value;
            ++generation[i];
        }
    };
    auto select = [&]() {
        int key = 0;
        for (int i = 0; i < w; ++i) key = key * radix + state[i];
        auto &row = tables[w][key];
        ++row.visits;
        return row.selected;
    };
    auto settle = [&](Session &s) {
        auto &p = s.pending;
        if (p.account < 0) return;
        if (p.failure == 0) {
            s.owner = p.account;
            ++complete;
        } else {
            ++refused;
            // A stale notification must not overwrite a more recent update.
            if (p.generation == generation[p.account]) update(p.account, p.failure);
            else ++stale;
            if (p.failure == 5) ++accepted_failure;
            else {
                int next = select();
                if (next >= 0 && next != p.account) {
                    ++moves;
                    s.owner = next;
                }
            }
        }
        p = {};
    };
    for (Count i = 0; i < turns; ++i) {
        if (i % 256 == 0) {
            for (auto &s : sessions) settle(s);
            sessions = {};
            w = widths[rng() % widths.size()];
            for (int j = 0; j < w; ++j) update(j, timing.empty() ? rng() % radix : 0);
        }
        auto expire = [&]() {
            ++clock;
            for (int j = 0; j < w; ++j) update(j, tick[state[j]]);
        };
        Timing t{1, 0, 0};
        if (timing.empty()) {
            if (rng() % 32 == 0) expire();
            if (rng() % 8 == 0) {
                int member = rng() % w;
                update(member, rng() % radix);
            }
            t.rank = rng() % sessions.size();
            for (auto &s : sessions)
                if (s.pending.account >= 0 && --s.pending.remaining == 0) settle(s);
        } else {
            t = timing[rng() % timing.size()];
            // Process completions before an equal-time expiry. A refusal that
            // finished seconds into a long idle gap cannot block the next day.
            int gap = t.gap;
            do {
                int step = std::min(gap, 3600 - seconds);
                for (auto &s : sessions)
                    if (s.pending.account >= 0) step = std::min(step, s.pending.remaining);
                for (auto &s : sessions)
                    if (s.pending.account >= 0 && (s.pending.remaining -= step) == 0) settle(s);
                seconds += step;
                gap -= step;
                if (seconds == 3600) {
                    expire();
                    seconds = 0;
                }
            } while (gap);
        }
        int active = 0;
        for (const auto &s : sessions) active += s.pending.account >= 0;
        if (churn && environment() % 8 == 0) {
            int member = environment() % w;
            int next = environment() % radix;
            if (state[member] != next) {
                ++transitions;
                in_flight += std::any_of(sessions.begin(), sessions.end(),
                    [&](const auto &thread) { return thread.pending.account == member; });
                update(member, next);
            }
        }
        // Move the recurring session to the front, evicting the oldest on a miss.
        if (!timing.empty()) {
            auto slot = sessions.begin() + std::min(t.rank, 7);
            std::rotate(sessions.begin(), slot, slot + 1);
        }
        auto &s = sessions[timing.empty() ? t.rank : 0];
        if (s.pending.account >= 0) {
            settle(s);
            --active;
        }
        if (t.rank == 8) s = {};
        overlap += active > 0;
        const auto index = rng() % shapes.size();
        ++frequencies[index];
        const auto &shape = shapes[index];
        int chosen = select();
        // Always draw independently in churn mode, even when dispatch stops.
        // Keep the old seed stream unchanged for the original campaign.
        int refusal = 0;
        if (churn && rng() % 100 == 0) refusal = 2 + rng() % 4;
        if (chosen < 0) ++stopped;
        else {
            int failure = churn ? refusal : rng() % (timing.empty() ? 12 : 100) == 0 ? 2 + rng() % 4 : 0;
            s.pending = {chosen, generation[chosen], timing.empty() ? int(1 + rng() % 7) : t.duration, failure};
        }
        bool &covered = seen[w][active > 0][s.owner >= 0 && chosen >= 0 && s.owner != chosen][s.pending.failure];
        const bool regular = sample < samples && i == sample * turns / samples;
        if (!covered || regular) {
            covered = true;
            std::cout << (regular ? "S " : "R ") << i << ' ' << shape[0] << ' ' << shape[1] << ' '
                      << active << ' ' << s.owner << ' ' << chosen << ' ' << w << ' '
                      << s.pending.failure << '\n';
            sample += regular;
        }
    }
    for (auto &s : sessions) settle(s);
    for (size_t k = 0; k < shapes.size(); ++k)
        std::cout << "H " << k << ' ' << frequencies[k] << '\n';
    for (int width : {1, 2, 4})
        for (size_t k = 0; k < tables[width].size(); ++k)
            if (auto visits = tables[width][k].visits)
                std::cout << "P " << width << ' ' << k << ' ' << visits << '\n';
    std::cout << "C " << transitions << ' ' << in_flight << '\n';
    std::cout << "T " << clock << ' ' << overlap << ' ' << stale << ' ' << complete << ' '
              << refused << ' ' << stopped << ' ' << moves << ' ' << accepted_failure << '\n';
    return complete + refused + stopped == turns && sample == samples ? 0 : 1;
}
