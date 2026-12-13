## HTTP bridge transcript batching

The flush interval limits how long the first nonterminal event waits for company. With a batch size of 32 and a 100 ms interval, three events at 0, 20 and 60 ms are eligible together at 100 ms. A burst of 65 already queued events drains as 32, 32 and 1 in successive passes. Terminal delivery does not wait for the interval. A cancelled append makes that transcript ineligible for replay because persistence may have stopped halfway through.
