package voice

import "testing"

func TestLocalStopEndsRingAndCancelsWakeTurn(t *testing.T) {
 for _,phase:=range []phase{phaseIdle,phaseListening,phaseThinking} {
  t.Run(phase.String(),func(t *testing.T){
   v,_,_:=stopRoom(t,false)
   v.turn.visible.Store(int32(phase))
   sound(t)
   v.Interrupt()
   if ringing.Load(){t.Fatal("local stop did not stop ringing")}
   select {
   case event:= <-v.turn.events:
    if event.kind!=evCancel {t.Fatalf("expected cancellation, got %v",event.kind)}
   default:t.Fatal("wake turn not canceled; stop could reach remote assistant")
   }
  })
 }
}
