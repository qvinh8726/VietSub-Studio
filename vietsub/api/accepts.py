"""The Flask side of declared request bodies: check a route's JSON body before the route runs."""
import functools

from flask import jsonify, request


def accepts(body, *, methods=("POST",)):
    """Check the JSON object body of a route against ``body`` (a ``schema.Body``) for the given methods.

    A body that is not a JSON object is left to the route, which already answers that
    case in its own words.
    """
    def decorate(view):
        @functools.wraps(view)
        def checked(*args, **kwargs):
            if request.method in methods:
                data = request.get_json(silent=True)
                if isinstance(data, dict):
                    problem = body.problem(data)
                    if problem is not None:
                        # A route with its own sentence keeps its old answer exactly; the others name the field.
                        answer = {"error": problem.message} if body.message else {"error": problem.message,
                                                                                    "field": problem.field}
                        return jsonify(answer), 400
            return view(*args, **kwargs)

        checked.__request_bodies__ = dict.fromkeys(methods, body)
        return checked
    return decorate
