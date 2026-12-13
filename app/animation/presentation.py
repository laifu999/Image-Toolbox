"""Compact, decimal sizes and evidence-based multi-stage job presentation."""
import time


def file_size(value):
    for unit in ('B','KB','MB','GB'):
        if value<1000 or unit=='GB':return f'{value:,.0f} B' if unit=='B' else f'{value:,.2f} {unit}'
        value/=1000


def elapsed_text(seconds):
    seconds=max(0,round(seconds));minutes,seconds=divmod(seconds,60);hours,minutes=divmod(minutes,60)
    return (f'{hours}h ' if hours else '')+(f'{minutes}m ' if minutes or hours else '')+f'{seconds}s'


class JobProgress:
    # Work-based milestones, not a timer. Unknown later stages have no invented ETA.
    ORDER=('Reading video','Processing frames','Generating palette','Encoding frames','Validating output','Saving file')
    WEIGHTS=(5,15,15,40,20,5)

    def __init__(self,stages=None,history=None):
        self.started=time.monotonic();self.stage=None;self.stage_started=self.started
        self.fraction=0.;self.rate=None;self.last=None;self.overall=0
        self.stages=tuple(stages or self.ORDER);self.history=history or {};self.durations={}

    def update(self,stage,done,total,measured_at=None):
        now=time.monotonic() if measured_at is None else measured_at
        if stage!=self.stage:
            if self.stage:self.durations[self.stage]=now-self.stage_started
            self.stage=stage;self.stage_started=now;self.rate=None;self.last=None
        if total:
            fraction=min(1,max(0,done/total));elapsed=now-self.stage_started
            if self.last and done>self.last[0] and now>self.last[1]:
                # Parallel results are muxed in bursts. An instantaneous rate
                # would report thousands of fps between adjacent writes. Smooth
                # the measured stage average instead of those tiny intervals.
                rate=done/max(elapsed,1e-9);self.rate=rate if self.rate is None else .25*rate+.75*self.rate
            self.last=(done,now)
        else:fraction=0
        weights=dict(zip(self.ORDER,self.WEIGHTS));denominator=sum(weights.get(s,5) for s in self.stages)
        index=self.stages.index(stage) if stage in self.stages else 0
        before=sum(weights.get(s,5) for s in self.stages[:index])
        self.overall=max(self.overall,min(99,int(100*(before+weights.get(stage,5)*fraction)/denominator)))
        future=self.stages[index+1:]
        # Later work is estimated only after a compatible earlier completed job
        # supplied measured stage durations. First jobs honestly say Calculating.
        eta=None
        if total and self.rate and all(s in self.history for s in future):
            eta=(total-done)/self.rate+sum(self.history[s] for s in future)
        speed=self.rate if stage=='Encoding frames' else None
        return self.overall,fraction if total else None,now-self.started,eta,speed
