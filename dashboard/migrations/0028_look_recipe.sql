-- The look recipe picked for a show: a light, a surface, a colour, a drawing style, camera effects and something in the air, as JSON
-- (the keys of src/autopilot/ingredients.json). '' is the show's look as it is. The engine reads it with each episode it works on.
ALTER TABLE shows ADD COLUMN mix TEXT NOT NULL DEFAULT '';
