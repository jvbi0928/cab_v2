"""A scalar or complete extrema inventory, without hiding local outliers."""
from .scene_package import number
from .strict_io import exact_fields

def scalar_bounds(value):
    if not isinstance(value,dict):
        scalar=number(value)
        return scalar,scalar
    exact_fields(value,{'minimum','maximum','sample_count','complete'})
    low,high=number(value['minimum']),number(value['maximum'])
    if (low>high or value['complete'] is not True or type(value['sample_count']) is not int
            or value['sample_count']<1):raise ValueError('invalid complete scalar extrema inventory')
    return low,high
