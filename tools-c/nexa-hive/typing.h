/* Tells when a text field has the cursor, in any app (typing.c). */
#ifndef NEXA_TYPING_H
#define NEXA_TYPING_H
/* changed(1): a field was entered, or tapped again; changed(0): it was left.
 * 0 if the compositor can't tell. */
int typing_watch(void (*changed)(int on));
#endif
