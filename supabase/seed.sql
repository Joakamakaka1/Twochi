-- Local only: `supabase db reset` and `supabase start` load it; `db push` never does.
-- Fictional people for development. Production data never enters this repository.

-- Dev password for the API's login role; production sets its own from Bitwarden.
alter role twochi_api password 'twochi-api-local';
-- And for the worker's (TWO-69).
alter role twochi_worker password 'twochi-worker-local';
-- And for the dumps' read-only role (ADR 0012).
alter role twochi_backup password 'twochi-backup-local';

-- A test couple that signs in with email and password, for the front in development.
insert into auth.users (
  instance_id, id, aud, role, email, encrypted_password, email_confirmed_at,
  raw_app_meta_data, raw_user_meta_data, created_at, updated_at,
  confirmation_token, email_change, email_change_token_new, recovery_token
)
select
  '00000000-0000-0000-0000-000000000000', u.id, 'authenticated', 'authenticated', u.email,
  extensions.crypt('twochi-local', extensions.gen_salt('bf')), now(),
  '{"provider": "email", "providers": ["email"]}', '{}', now(), now(), '', '', '', ''
from (values
  ('00000000-0000-4000-8000-00000000a11c'::uuid, 'alice@twochi.test'),
  ('00000000-0000-4000-8000-00000000b20b'::uuid, 'bruno@twochi.test')
) as u (id, email);

insert into auth.identities (
  id, user_id, provider_id, identity_data, provider, last_sign_in_at, created_at, updated_at
)
select gen_random_uuid(), u.id, u.id::text,
       jsonb_build_object('sub', u.id::text, 'email', u.email), 'email', now(), now(), now()
from auth.users u
where u.email in ('alice@twochi.test', 'bruno@twochi.test');

insert into app.couples (id) values ('00000000-0000-4000-8000-0000000c0de1');

insert into app.profiles (user_id, couple_id, display_name) values
  ('00000000-0000-4000-8000-00000000a11c', '00000000-0000-4000-8000-0000000c0de1', 'Alice'),
  ('00000000-0000-4000-8000-00000000b20b', '00000000-0000-4000-8000-0000000c0de1', 'Bruno');

-- Each pet represents one of them and the other cares for it.
insert into app.pets (id, couple_id, represents_user_id, caretaker_user_id, name, model_key)
values
  ('00000000-0000-4000-8000-0000000fa11c', '00000000-0000-4000-8000-0000000c0de1',
   '00000000-0000-4000-8000-00000000a11c', '00000000-0000-4000-8000-00000000b20b',
   'Ali', 'placeholder'),
  ('00000000-0000-4000-8000-0000000fb20b', '00000000-0000-4000-8000-0000000c0de1',
   '00000000-0000-4000-8000-00000000b20b', '00000000-0000-4000-8000-00000000a11c',
   'Bru', 'placeholder');

insert into app.pet_needs (pet_id, couple_id, need, value, updated_at)
select p.id, p.couple_id, n.need, 80, now()
from app.pets p
cross join unnest(array['hunger', 'energy', 'hygiene', 'fun', 'affection']) as n (need);

-- Tastes to discover in the browser, as each person would rate the pet that represents
-- them: at least a favourite and a disgust per pet, among foods and activities.
insert into app.item_affinities (couple_id, pet_id, item_key, affinity)
select '00000000-0000-4000-8000-0000000c0de1', t.pet_id, t.item_key, t.affinity
from (values
  ('00000000-0000-4000-8000-0000000fa11c'::uuid, 'tortilla', 2),
  ('00000000-0000-4000-8000-0000000fa11c'::uuid, 'ice_cream', 1),
  ('00000000-0000-4000-8000-0000000fa11c'::uuid, 'broccoli', -2),
  ('00000000-0000-4000-8000-0000000fa11c'::uuid, 'dance', 2),
  ('00000000-0000-4000-8000-0000000fa11c'::uuid, 'reading', -2),
  ('00000000-0000-4000-8000-0000000fb20b'::uuid, 'sushi', 2),
  ('00000000-0000-4000-8000-0000000fb20b'::uuid, 'pizza', 1),
  ('00000000-0000-4000-8000-0000000fb20b'::uuid, 'salad', -2),
  ('00000000-0000-4000-8000-0000000fb20b'::uuid, 'video_games', 2),
  ('00000000-0000-4000-8000-0000000fb20b'::uuid, 'ball', -2)
) as t (pet_id, item_key, affinity);

-- A fictional Ficha (spec TWO-60): each person says how they are and how they see the
-- other, Alice has a sensitive topic only she reads, and she switched off one of
-- Bruno's traits about her. The order of the rows is the order written.
insert into app.persona_traits (
  couple_id, pet_id, author_user_id, perspective, category, content, is_active,
  idempotency_key, created_at
)
select '00000000-0000-4000-8000-0000000c0de1', t.pet_id, t.author_user_id,
       t.perspective, t.category, t.content, t.is_active, 'seed-' || t.n,
       now() - make_interval(mins => 100 - t.n)
from (values
  -- About Alice, on Ali: what she says of herself.
  (1, '00000000-0000-4000-8000-0000000fa11c'::uuid,
   '00000000-0000-4000-8000-00000000a11c'::uuid, 'self', 'likes',
   'Le encanta la tortilla con cebolla', true),
  (2, '00000000-0000-4000-8000-0000000fa11c'::uuid,
   '00000000-0000-4000-8000-00000000a11c'::uuid, 'self', 'dislikes',
   'Odia el brócoli hervido', true),
  (3, '00000000-0000-4000-8000-0000000fa11c'::uuid,
   '00000000-0000-4000-8000-00000000a11c'::uuid, 'self', 'sayings',
   'Dice «madre mía» cuando algo le sorprende', true),
  (4, '00000000-0000-4000-8000-0000000fa11c'::uuid,
   '00000000-0000-4000-8000-00000000a11c'::uuid, 'self', 'sensitive',
   'No le gusta hablar del trabajo los domingos', true),
  -- About Alice, on Ali: how Bruno sees her.
  (5, '00000000-0000-4000-8000-0000000fa11c'::uuid,
   '00000000-0000-4000-8000-00000000b20b'::uuid, 'partner', 'quirks',
   'Canta en la ducha aunque no se sepa la letra', true),
  (6, '00000000-0000-4000-8000-0000000fa11c'::uuid,
   '00000000-0000-4000-8000-00000000b20b'::uuid, 'partner', 'reactions',
   'Con hambre se pone gruñona y dice que se muere', false),
  -- About Bruno, on Bru: what he says of himself.
  (7, '00000000-0000-4000-8000-0000000fb20b'::uuid,
   '00000000-0000-4000-8000-00000000b20b'::uuid, 'self', 'routines',
   'Se toma un café antes de decir nada por la mañana', true),
  (8, '00000000-0000-4000-8000-0000000fb20b'::uuid,
   '00000000-0000-4000-8000-00000000b20b'::uuid, 'self', 'inside_jokes',
   'Llama «el bicho» a la aspiradora', true),
  -- About Bruno, on Bru: how Alice sees him.
  (9, '00000000-0000-4000-8000-0000000fb20b'::uuid,
   '00000000-0000-4000-8000-00000000a11c'::uuid, 'partner', 'likes',
   'Se pierde en las tiendas de videojuegos', true),
  (10, '00000000-0000-4000-8000-0000000fb20b'::uuid,
   '00000000-0000-4000-8000-00000000a11c'::uuid, 'partner', 'sayings',
   'Contesta «ahora voy» y tarda media hora', true)
) as t (n, pet_id, author_user_id, perspective, category, content, is_active);

-- Fictional style samples (TWO-63): a few messages each person pasted on their own pet,
-- which only they read. The order of the rows is the order pasted.
insert into app.style_samples (
  couple_id, pet_id, author_user_id, content, idempotency_key, created_at
)
select '00000000-0000-4000-8000-0000000c0de1', t.pet_id, t.author_user_id, t.content,
       'seed-sample-' || t.n, now() - make_interval(mins => 50 - t.n)
from (values
  -- Alice's, on Ali.
  (1, '00000000-0000-4000-8000-0000000fa11c'::uuid,
   '00000000-0000-4000-8000-00000000a11c'::uuid,
   'jajaja vale, pero el café lo pagas tú'),
  (2, '00000000-0000-4000-8000-0000000fa11c'::uuid,
   '00000000-0000-4000-8000-00000000a11c'::uuid,
   'madre mía, qué día llevo 😩'),
  (3, '00000000-0000-4000-8000-0000000fa11c'::uuid,
   '00000000-0000-4000-8000-00000000a11c'::uuid,
   '¿cenamos tortilla? di que sí porfa'),
  -- Bruno's, on Bru.
  (4, '00000000-0000-4000-8000-0000000fb20b'::uuid,
   '00000000-0000-4000-8000-00000000b20b'::uuid,
   'ahora voy, dame cinco min'),
  (5, '00000000-0000-4000-8000-0000000fb20b'::uuid,
   '00000000-0000-4000-8000-00000000b20b'::uuid,
   'buah, el bicho se ha vuelto a atascar'),
  (6, '00000000-0000-4000-8000-0000000fb20b'::uuid,
   '00000000-0000-4000-8000-00000000b20b'::uuid,
   'oki 👍 luego hablamos')
) as t (n, pet_id, author_user_id, content);
