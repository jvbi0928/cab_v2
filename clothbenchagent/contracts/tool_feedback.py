"""Actionable tool-contract errors without changing admission rules."""


class ToolContractError(ValueError):
    def __init__(self, message, **help_fields):
        super().__init__(message)
        self.tool_help = help_fields


def bounded_list(value, field, minimum, maximum):
    if not isinstance(value, list):
        raise ToolContractError('%s must be a list; received %s' % (field,type(value).__name__),
            field=field,code='INVALID_TYPE',observed_type=type(value).__name__,expected='list',
            minimum=minimum,maximum=maximum,next_action='Submit a list; do not add evidence to fix a type error.')
    count=len(value)
    if not minimum<=count<=maximum:
        code='TOO_FEW_ITEMS' if count<minimum else 'TOO_MANY_ITEMS'
        raise ToolContractError('%s has %d items; allowed %d..%d (%s)' % (field,count,minimum,maximum,code),
            field=field,code=code,observed_count=count,minimum=minimum,maximum=maximum,
            next_action=('Add the missing required entries.' if count<minimum else
                'Select the relevant entries within the limit; adding more entries cannot resolve this error.'))
    return value
