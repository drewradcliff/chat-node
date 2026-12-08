// Conversation flow on the device. One task ("conv") owns every change of the
// conversation state, so the gateway's `state` messages, wake words, taps,
// end of playback and the local timeouts are applied one at a time, in order.
//
//   idle       --wake word / tap-------------------> listening   (sends wake)
//   listening  --tap------------------------------->  idle       (sends cancel)
//   listening  --no speech / silence / max length--> idle       (sends listen_end)
//   thinking   --tap------------------------------->  idle       (sends cancel)
//   thinking   --wake word------------------------->  listening  (sends interrupt)
//   speaking   --tap------------------------------->  idle       (stops playback, sends interrupt)
//   speaking   --wake word------------------------->  listening  (stops playback, sends interrupt)
//   speaking   --playback finished----------------->  listening, follow-up window
//                                                     (sends playback_done follow_up:true)
//   any        --gateway `state` (not stale)------->  that state
//
// Everything else (end of the user's turn, barge-in on the open mic, ending
// the conversation) is the gateway's decision. See PROTOCOL.md.
#pragma once

#include <stdbool.h>
#include <stdint.h>
#include "esp_err.h"
#include "app_state.h"

esp_err_t conversation_init(void);

// All of these only queue an event and return; safe from any task.
void conversation_wake_word(void);
void conversation_tap(void);
void conversation_playback_done(void);
void conversation_mute_changed(bool muted);
// has_turn: the message carried a "turn" field.
void conversation_gateway_state(conv_state_t s, bool has_turn, uint32_t turn);
