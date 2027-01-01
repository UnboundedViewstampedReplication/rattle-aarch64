/* The first library. It needs the second one, so it has a search path of its own. */
extern int two_value(void);

int one_value(void) { return 1000 + two_value(); }
