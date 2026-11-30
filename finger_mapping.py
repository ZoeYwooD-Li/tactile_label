"""Physical finger names -> original ROS suffix. Shared by deformation and wrench."""
FINGERS=['thumb','index','middle','ring','pinky']
ROS_SUFFIX={'left':dict(zip(FINGERS,FINGERS)), 'right':dict(zip(FINGERS,reversed(FINGERS)))}
MAPPING_VERSION='physical-fingers-v1-right-reversed'
def topic(hand,physical,kind):
    return f'/sharpa/{hand}/tactile/{ROS_SUFFIX[hand][physical]}/{kind}'
def topic_map():
    return {hand:{f:{kind:topic(hand,f,kind) for kind in ['deformation','wrench']} for f in FINGERS} for hand in ROS_SUFFIX}
