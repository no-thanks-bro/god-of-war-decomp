# calls: other callees, or another number of the same call

## Missing or extra calls

- A small getter is called in the game, ours is inlined -> it is an ordinary function (defined in a `.cpp`), not in the class.
  If its body is in a header all the same: the compiler never inlines a function that holds a static variable (`static const u32 LAST = 1;`).
- A call `__4cFoo` where ours writes the constructor out -> the class has its own `cFoo() {}` or a constructor in a `.cpp`; the other way round:
  the body belongs into the class.
- `memset` of a small object is a call, ours clears it with `por; sq` -> the size or pointer comes through an inline function:
  `inline void clear(WORK *p) { memset(p, 0, sizeof(*p)); }`.
- `strcpy` of a literal: ours a call or byte moves, the game word moves -> the type of the destination, code.md "Copies".
- A virtual call where ours calls directly (or the other way round) -> pointer or reference against object: a call on an object itself is direct,
  `obj->cBase::move()` too.
- `_$_4cFoo` or `__builtin_delete` in a function that names neither -> a local or temporary object with a destructor, or a member with one.
- `cManager<T>::create` hidden by an overload of the derived class -> name the base: `Mgr.cManager<cFoo>::create(no)`.

## The same call once or several times

GCC joins equal ends of blocks after registers are given (cross jumping). It joins from the last instruction upwards, so what comes last decides.

- The call stands twice in the game, ours once -> assign in both arms and return behind them: `p = f(a);` / `p = f(b);` ... `return p;`.
  `return f(..);` in each arm is joined.
- One `jalr` fewer in ours: two `case`s with the same call were joined -> a further `case` falls through into the common statement:
  `if (!f()) break; /* fall through */ case END: next();`.
- The same call in each arm of an `if` chain is kept apart in the game -> the assignment behind it stands once, after the chain:
  `if (a) f(1, x); else if (b) f(2, y); text = T;`.
- The arms of a `switch` call the same function: ours joins them far up, the game sets up all arguments in each -> an argument that is read through
  an inline getter with a loop or a test in it (`getParts(0)` for `m_pChild`).
- A call stands once behind a `switch` whose cases only load its first argument, and a pointer is read in the slot (`beql; lw a2`) ->
  every case has the whole statement, `if (obj->init(tbl_a) == 0) { ...; return; } break;`. A variable for the argument leaves one `lw` too many.
- The game keeps equal tails apart, or joins more than ours -> move the last common call or the `return 1;` out of the arms, or back in.
- The same block stands in several cases and the game has it once, in the middle of one case -> the last copy in the source is the one that stays.

## Order of calls

- Same callees, other order -> the order of evaluation: arguments are worked out last to first unless one is put into a local first.
  An address or argument that is computed before a condition which is itself an argument: `u32 isLow = y + 10.0f < to.y; f(this, &to, isLow);`.
- `F(m, 'y', G(..))` against `ang = G(..); F(m, 'y', ang);`: both occur; the registers of the addresses tell.
