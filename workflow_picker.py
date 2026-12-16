"""Filter workflow choices in the bot's Kibana space. Recheck before execution."""
import time


def available(workflow, tag=""):
    definition = workflow.get("definition") or {}
    enabled = workflow.get("enabled", definition.get("enabled"))
    tags = workflow.get("tags", definition.get("tags")) or []
    return enabled is True and (not tag or tag in tags)


class WorkflowPicker:
    def __init__(self, api, tag="", users="", clock=time.monotonic):
        self.api = api
        self.tag = tag.strip()
        self.users = {u.strip() for u in users.split(",") if u.strip()}
        self.cache = {}
        self.clock = clock

    def allowed(self, user):
        return not self.users or user in self.users

    async def choices(self, user, query):
        if not self.allowed(user):
            return []
        query = query.strip()[:4096]
        now = self.clock()
        cached = self.cache.get(query)
        if cached and now < cached[0]:
            return cached[1]
        workflows = await self.api.list_workflows(query, self.tag)
        options = []
        for workflow in workflows:
            wid = workflow.get("id") or workflow.get("workflow_id")
            if not wid or not available(workflow, self.tag):
                continue
            name = workflow.get("name") or wid
            options.append({"text": {"type": "plain_text", "text": str(name)[:75]},
                            "value": str(wid)})
            if len(options) == 100:
                break
        if len(self.cache) >= 64:
            self.cache.pop(next(iter(self.cache)))
        self.cache[query] = (now + 15, options)
        return options

    async def checked(self, user, wid):
        if not self.allowed(user):
            raise PermissionError("Workflow access denied")
        workflow = await self.api.get_workflow(wid)
        if not available(workflow, self.tag):
            self.cache.clear()
            raise PermissionError("Workflow unavailable")
        return workflow
