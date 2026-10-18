#pragma once

#include <stdbool.h>

/**
 * Three-level action outcome, replacing the old `success = !stop_requested`.
 *
 * The old signal only said "the worker returned", which is true for almost every
 * run, including runs that observed nothing at all. That made the feedback
 * useless for learning. These two axes are deliberately separate:
 *
 *   execution  -> did the command run to completion?
 *   observation -> is the resulting data usable?
 *
 * A clean dwell that saw nothing is `Completed` + `Empty`: a legitimate,
 * often informative result. It must not be scored as a failure.
 */

/** How the command itself ended. */
typedef enum {
    FlipperGotchiExecutionCompleted = 0,
    FlipperGotchiExecutionStopped, /**< operator stop: not a fault */
    FlipperGotchiExecutionTimeout,
    FlipperGotchiExecutionError,
} FlipperGotchiExecutionOutcome;

/** Whether the resulting observation is usable. */
typedef enum {
    /** No observation signal is wired for this action yet. Carries no information
        about value, and must never be treated as success. */
    FlipperGotchiObservationUnknown = 0,
    FlipperGotchiObservationValid,
    /** Ran cleanly, saw nothing. Not a failure. */
    FlipperGotchiObservationEmpty,
    /** Data arrived but is untrustworthy (parse error, transport fault). */
    FlipperGotchiObservationFailed,
} FlipperGotchiObservationOutcome;

typedef struct {
    FlipperGotchiExecutionOutcome execution;
    FlipperGotchiObservationOutcome observation;
} FlipperGotchiActionOutcome;

/**
 * True when the run produced nothing trustworthy: a timeout, an execution
 * error, or a failed observation. `Empty` and `Unknown` are NOT faults.
 */
bool flippergotchi_outcome_is_fault(const FlipperGotchiActionOutcome* outcome);

const char* flippergotchi_execution_outcome_name(FlipperGotchiExecutionOutcome value);
const char* flippergotchi_observation_outcome_name(FlipperGotchiObservationOutcome value);
