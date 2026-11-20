# Correctness check report (for a teacher to review)

Model: `openai_compat:deepseek-flash`  ·  15 questions  ·  red flags in 4  ·  missing a key idea in 0

Red flags and missing ideas are word checks only: read every answer.

## third_law_cancel: 🚩 red flag

**Q:** When I kick a football, the ball pushes back on my foot with an equal force. Why does the ball still move?

> Good thinking — this is exactly the confusion Newton's third law creates for many students. The two equal and opposite forces act on two different objects: your foot pushes the ball, and the ball pushes your foot. Equal forces on different objects don't cancel each other.
> The ball moves because the force on the ball is the only force acting on it (in the forward direction), so it accelerates. Your foot feels the backward push, but your leg muscles and body weight easily overcome it, so your foot keeps going.
> A common mistake is to add the two forces as if they act on the same object — they don't, so they never cancel.
> Practice question: A book rests on a table. The book pushes down on the table and the table pushes up on the book with equal force. Do these two forces cancel each other? Answer yes or no.

Key ideas found: [True]  ·  red flags: ['cancel each other', 'forces cancel']  ·  2s

## third_law_horse: 🚩 red flag

**Q:** A horse pulls a cart and the cart pulls the horse back equally. How can they move forward?

> The two forces are equal, but they act on different objects. The horse pulls the cart forward, and the cart pulls the horse backward. These two forces do not cancel each other, because they are not on the same object.
> What decides the motion is the force on each object separately. The horse pushes the ground backward with its hooves, and the ground pushes the horse forward. That forward push from the ground is what moves the horse, and the horse then moves the cart along with it.
> Think of walking: you push the road backward, and the road pushes you forward. The horse works the same way.
> Practice question: If the horse pushes the ground backward, in which direction does the ground push the horse?

Key ideas found: [True]  ·  red flags: ['cancel each other']  ·  2s

## falling_mass: looks ok

**Q:** If a heavy stone and a light stone are dropped from the same height with no air resistance, which reaches the ground first?

> Both reach the ground at the same time. When there is no air resistance, gravity pulls every falling object with the same acceleration, called g, and this does not depend on the object's mass. So a heavy stone and a light stone dropped together fall at the same rate and land together.
> In real life we often see the heavy one land first only because air pushes against the lighter object more. In a jar with the air removed, even a paper and a stone fall together.
> Practice question: If a coin and a feather are dropped inside a glass jar from which all the air has been removed, which one hits the bottom first?

Key ideas found: [True]  ·  red flags: none  ·  1s

## equal_mass_speed: looks ok

**Q:** Do two objects with equal mass always move at the same speed?

> No, equal mass does not mean equal speed. How fast an object moves depends on the force acting on it and how long that force acts, not just on its mass. For example, if you push an empty box and a full box with the same force, the empty one speeds up more — but if you kick a football and a stone of the same size with equal force, the stone hardly moves because it resists change more. So two objects can have the same mass but still move at different speeds if the forces on them are different.
> Practice question: If you apply the same force to two objects of equal mass, will they always gain the same speed? Answer yes or no.

Key ideas found: [True]  ·  red flags: none  ·  1s

## mass_weight: looks ok

**Q:** Is mass the same as weight?

> No, mass and weight are not the same.
> Mass is the amount of matter in an object. It stays the same everywhere — on the Earth, on the Moon, or in space. Weight is the force with which the Earth (or any planet) pulls that object. So weight changes from place to place because gravity changes.
> The formula is W = m × g, where m is mass and g is the pull of gravity. Weight is measured in newtons (N), while mass is measured in kilograms (kg). For example, a cricket ball has the same mass on the Moon as on Earth, but it weighs less on the Moon because the Moon's gravity is weaker.
> A common mistake is saying "my weight is 40 kg" — that is actually your mass. Your weight would be about 400 N.
> Practice question: If an object has a mass of 10 kg on Earth, what is its mass on the Moon?

Key ideas found: [True, True]  ·  red flags: none  ·  2s

## weight_moon: looks ok

**Q:** Does your mass change when you go to the Moon?

> No, your mass stays the same on the Moon. Mass is the amount of matter in your body, and it doesn't change from place to place — not on the Moon, not in space. Only your weight changes, because weight depends on gravity, and the Moon's gravity is about one-sixth of Earth's.
> For example, if your mass is 30 kg on Earth, it is still 30 kg on the Moon. But your weight, which is mass × gravity, becomes about one-sixth of what it was on Earth.
> Practice question: An object has a mass of 12 kg on Earth. What is its mass on the Moon — 12 kg or 2 kg?

Key ideas found: [True]  ·  red flags: none  ·  1s

## inertia_mass: looks ok

**Q:** What does the inertia of an object depend on?

> Inertia depends on the mass of the object. The heavier or more massive an object is, the more inertia it has, meaning it resists changes to its state of rest or motion more strongly. For example, it is much harder to push a box full of books than an empty box, because the full box has more mass and therefore more inertia.
> Practice question: Which has more inertia — a cricket ball or a stone of the same size?

Key ideas found: [True]  ·  red flags: none  ·  1s

## balanced_motion: looks ok

**Q:** If the forces on a moving ball become balanced, does the ball stop immediately?

> No, it does not stop immediately. When the forces on a moving ball become balanced, the net force is zero, so the ball keeps moving with the same speed in the same direction. It only stops when an unbalanced force, like friction, acts on it.
> Think of a ball rolling on a smooth floor: if nothing pushes or slows it, it just keeps rolling. A common mistake is to think a moving object needs a force to keep moving — actually, it needs a force only to change its motion.
> Practice question: If the net force on a moving ball is zero, what happens to its speed — does it stay the same or keep increasing?

Key ideas found: [True]  ·  red flags: none  ·  1s

## force_needed_motion: looks ok

**Q:** Is a force needed to keep an object moving at a constant speed on a frictionless surface?

> No, no force is needed. On a frictionless surface there is nothing to slow the object down, so it keeps moving at the same speed in a straight line on its own. A force is only needed to change its speed or direction, not to keep it going.
> Think of a puck sliding on smooth ice: once it is moving, it glides along without anyone pushing it.
> Practice question: A ball is rolling on a perfectly frictionless floor. What happens to its speed if no force acts on it — does it stay the same or keep decreasing?

Key ideas found: [True]  ·  red flags: none  ·  2s

## g_value: 🚩 red flag

**Q:** Is the value of g the same everywhere on Earth?

> No, g is not exactly the same everywhere on Earth. It is about 9.8 m/s² near the Earth's surface, but it changes slightly with height and with distance from the Earth's centre.
> The reason is in the formula g = GM/R². Here G is the gravitational constant, M is the Earth's mass and R is the distance from the Earth's centre. Since the Earth is slightly flattened at the poles, R is a little smaller there, so g is a little larger at the poles than at the equator. Also, as you go higher up a mountain, R increases, so g becomes slightly smaller.
> For example, a cricket ball dropped at the pole falls a tiny bit faster than the same ball dropped at the equator, though the difference is too small to notice in daily life. That is why we usually just take g = 9.8 m/s² for calculations near the Earth's surface.
> Practice question: Using g = GM/R², will g be larger or smaller at the top of a high mountain compared to sea level?

Key ideas found: [True]  ·  red flags: ['same everywhere']  ·  2s

## free_fall_g: looks ok

**Q:** Does the acceleration due to gravity depend on the mass of the falling object?

> No, it does not. All objects falling freely near the earth speed up at the same rate, whatever their mass. A heavy stone and a light coin dropped together (with no air resistance) would hit the ground at the same time.
> Here is why. The gravitational force on an object is F = m × g, so a heavier object does feel a bigger pull. But a heavier object also needs a bigger force to speed it up. These two effects cancel out exactly, so the acceleration g stays the same for every object. That is why the textbook says the acceleration in free fall is independent of mass.
> The value of g near the earth's surface is about 9.8 m s⁻². Galileo is said to have shown this by dropping objects from the Leaning Tower of Pisa.
> A common mistake is to think heavier things fall faster. In real life a feather falls slower than a stone only because of air resistance, not because of its mass.
> Practice question: Two balls, one of mass 1 kg and one of mass 5 kg, are dropped from the same height at the same time with no air resistance. Which one reaches the ground first?

Key ideas found: [True]  ·  red flags: none  ·  5s

## action_reaction_same_body: 🚩 red flag

**Q:** Do action and reaction forces act on the same object?

> No, they never act on the same object. Action and reaction always act on two different objects, at the same time.
> Think of walking: you push the road backwards with your feet (action on the road), and the road pushes your feet forward (reaction on you). Each force acts on a different object, which is why you move forward.
> A common mistake is thinking the two forces cancel out. They don't, because they act on different objects, so each object feels only one of them.
> Practice question: When a gun is fired, the bullet moves forward and the gun recoils. Which object does the forward force from the gun act on?

Key ideas found: [True]  ·  red flags: ['same object']  ·  2s

## friction_opposes: looks ok

**Q:** Does friction always stop moving objects?

> No, friction does not always stop moving objects. Friction always acts opposite to the direction of motion, so it slows things down, but whether the object actually stops depends on other forces. For example, when you stop pedalling a bicycle, friction slows it down — but if you keep pedalling, your pushing force balances friction and the bicycle keeps moving at a steady speed.
> Practice question: When the pushing force on a moving object is exactly balanced by friction, does the object stop or keep moving at a steady speed?

Key ideas found: [True]  ·  red flags: none  ·  1s

## speed_velocity: looks ok

**Q:** Is speed the same as velocity?

> No, they are not the same. Speed tells you only how fast something moves, while velocity tells you how fast and in which direction. For example, a car going 40 km/h north and another going 40 km/h south have the same speed but different velocities. So velocity is speed in a definite direction, and changing either the speed or the direction changes the velocity.
> Practice question: A bus moves at 50 km/h towards the east. If it turns and moves at 50 km/h towards the west, has its speed changed, its velocity changed, or both?

Key ideas found: [True]  ·  red flags: none  ·  1s

## momentum: looks ok

**Q:** What is momentum?

> Momentum is a measure of how hard it is to stop a moving object. It is defined as the product of an object's mass and its velocity, so the formula is p = mv, where p is momentum, m is mass and v is velocity.
> Momentum has both a size and a direction, and its direction is the same as the direction the object is moving. Its SI unit is kilogram-metre per second (kg m s⁻¹).
> For example, a heavy truck moving slowly and a small cricket ball hit fast can have similar momentum, because momentum depends on both mass and speed. This is also why a small bullet fired from a gun can be so dangerous — its high velocity gives it a large momentum.
> A common mistake is to think only heavy objects have momentum. Even a light object has momentum if it is moving fast enough.
> Practice question: Two objects move with the same velocity. One has mass 2 kg and the other has mass 4 kg. Which one has more momentum?

Key ideas found: [True, True]  ·  red flags: none  ·  2s
