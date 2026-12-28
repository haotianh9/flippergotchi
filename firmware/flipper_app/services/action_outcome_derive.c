#include "action_outcome_derive.h"

#include "app_config.h"

FlipperGotchiActionOutcome flippergotchi_action_outcome_from_signals(
    const FlipperGotchiOutcomeSignals* signals,
    FlipperGotchiActionKind action) {
    FlipperGotchiActionOutcome outcome = {
        .execution = FlipperGotchiExecutionCompleted,
        .observation = FlipperGotchiObservationUnknown,
    };
    if(!signals) return outcome;

    outcome.execution =
        signals->stopped ? FlipperGotchiExecutionStopped : FlipperGotchiExecutionCompleted;

    /* start_run() resets each "seen" flag per action, so a true value means the
       signal arrived during this run, not that it leaked from an earlier one. */
    switch(action) {
    case FlipperGotchiActionKindTargetedBeaconSniffer:
        outcome.observation =
            signals->target_seen ? FlipperGotchiObservationValid : FlipperGotchiObservationEmpty;
        break;
    case FlipperGotchiActionKindRouterLinkCheck:
        /* A join with no IP is an empty observation, not a fault. */
        outcome.observation =
            signals->router_ip_seen ? FlipperGotchiObservationValid : FlipperGotchiObservationEmpty;
        break;
    case FlipperGotchiActionKindRouterSpeedTest:
        outcome.observation = signals->speed_test_seen ? FlipperGotchiObservationValid :
                                                        FlipperGotchiObservationEmpty;
        break;
    /* Passive instruments have no dedicated validity flag, but they do have a
       real event counter. Events during the dwell ARE the observation. Leaving
       these Unknown would exclude every passive run from learning. */
    case FlipperGotchiActionKindApScan:
    case FlipperGotchiActionKindBeaconSniffer:
    case FlipperGotchiActionKindTrackedAp:
    case FlipperGotchiActionKindPacketSniffer:
    case FlipperGotchiActionKindActiveScan:
    case FlipperGotchiActionKindDirectedActiveScan:
    case FlipperGotchiActionKindPassiveCsiSummary:
    case FlipperGotchiActionKindPassiveCsiRaw:
    case FlipperGotchiActionKindRouterCsiSummary:
    case FlipperGotchiActionKindRouterCsiRaw:
    case FlipperGotchiActionKindEapolCaptureManual:
    case FlipperGotchiActionKindEapolCaptureDeauthLab:
    case FlipperGotchiActionKindActiveDeauthTrial:
        outcome.observation = (signals->telemetry_events > signals->event_snapshot) ?
                                  FlipperGotchiObservationValid :
                                  FlipperGotchiObservationEmpty;
        break;
    case FlipperGotchiActionKindLabTxStatus:
    case FlipperGotchiActionKindWifiLabSta:
    case FlipperGotchiActionKindBleLabAdv:
    case FlipperGotchiActionKindBleLabGattServer:
#if !FLIPPERGOTCHI_PUBLIC_RELEASE
    case FlipperGotchiActionKindWifiLabSoftAp:
    case FlipperGotchiActionKindBleLabGattClient:
    case FlipperGotchiActionKindEspNowPeer:
#endif
        outcome.observation = (signals->telemetry_events > signals->event_snapshot) ?
                                  FlipperGotchiObservationValid :
                                  FlipperGotchiObservationEmpty;
        break;
    default:
        break;
    }

    return outcome;
}
