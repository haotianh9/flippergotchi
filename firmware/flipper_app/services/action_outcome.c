#include "action_outcome.h"

bool flippergotchi_outcome_is_fault(const FlipperGotchiActionOutcome* outcome) {
    if(!outcome) return false;

    if(outcome->execution == FlipperGotchiExecutionTimeout ||
       outcome->execution == FlipperGotchiExecutionError) {
        return true;
    }
    return outcome->observation == FlipperGotchiObservationFailed;
}

const char* flippergotchi_execution_outcome_name(FlipperGotchiExecutionOutcome value) {
    switch(value) {
    case FlipperGotchiExecutionCompleted:
        return "completed";
    case FlipperGotchiExecutionStopped:
        return "stopped";
    case FlipperGotchiExecutionTimeout:
        return "timeout";
    case FlipperGotchiExecutionError:
        return "error";
    default:
        return "unknown";
    }
}

const char* flippergotchi_observation_outcome_name(FlipperGotchiObservationOutcome value) {
    switch(value) {
    case FlipperGotchiObservationValid:
        return "valid";
    case FlipperGotchiObservationEmpty:
        return "empty";
    case FlipperGotchiObservationFailed:
        return "failed";
    case FlipperGotchiObservationUnknown:
    default:
        return "unknown";
    }
}
