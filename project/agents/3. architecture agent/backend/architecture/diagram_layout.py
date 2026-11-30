"""Build and validate the diagram as read by an architect in the PNG viewer."""

import re
from collections import Counter
from textwrap import fill

import yaml

CLOUD = "ArchitectureCloud"
MAX_LINKS = 16
MAX_RESOURCE_LINKS = 6
POINT_SEPARATOR = re.compile(r"\s*[·•∙⋅‧・]\s*|(?<=\s)\.(?=\s)")
GROUPS = (
    (
        "Access",
        "Acceso",
        (
            "WAFv2",
            "CloudFront",
            "Cognito",
            "ApiGateway",
            "ApiGatewayV2",
            "ElasticLoadBalancingV2",
        ),
    ),
    (
        "Compute",
        "Procesamiento",
        ("Lambda", "StepFunctions", "EC2::Instance", "ECR", "ECS", "EKS"),
    ),
    ("Network", "Red", ("EC2",)),
    ("Data", "Datos", ("S3", "DynamoDB", "RDS", "SQS", "SNS", "Events")),
    ("Security", "Seguridad", ("KMS", "IAM")),
    ("Observability", "Observabilidad", ("Logs",)),
)
SERVICE_ICONS = {
    "AWS::WAFv2::WebACL": "AWS::WAFv2",
    "AWS::Lambda::Function": "AWS::Lambda",
    "AWS::DynamoDB::Table": "AWS::DynamoDB",
    "AWS::SQS::Queue": "AWS::SQS",
}


def clean_diagram_text(value, separator=" / "):
    return POINT_SEPARATOR.sub(separator, value)


def _group_for(resource_type):
    aws_type = resource_type.removeprefix("AWS::")
    for group, _, prefixes in GROUPS:
        for order, prefix in enumerate(prefixes):
            if aws_type == prefix or aws_type.startswith(f"{prefix}::"):
                return group, order
    raise ValueError(f"No hay un grupo de diagrama para {resource_type}.")


def _title(resource):
    title = clean_diagram_text(resource["Title"], "\n")
    if resource["Type"].startswith("AWS::ApiGateway") and not re.search(
        r"API\s*Gateway", title, re.IGNORECASE
    ):
        title = f"Amazon API Gateway\n{title}"
    return "\n".join(fill(line.strip(), width=25) for line in title.splitlines())


def _links_by_pair(links, groups=None):
    pairs = {}
    for link in links:
        source, target = link["Source"], link["Target"]
        if groups is not None:
            source, target = groups[source], groups[target]
            if source == target:
                continue
        key = tuple(sorted((source, target)))
        pairs.setdefault(key, {}).setdefault((source, target), []).append(link)
    return pairs


def _drawing_links(links, group_by_node):
    functional = [link for link in links if link.get("LineStyle") != "dashed"]
    pairs = _links_by_pair(functional or links)
    degree = Counter(node for pair in pairs for node in pair)
    aggregate = len(pairs) > MAX_LINKS or any(
        count > MAX_RESOURCE_LINKS for count in degree.values()
    )
    if aggregate:
        pairs = _links_by_pair(functional or links, group_by_node)
    degree = Counter(node for pair in pairs for node in pair)
    result = []
    for directions in pairs.values():
        (source, target), uses = next(iter(directions.items()))
        dependency = not functional
        direct_access_to_data = (
            group_by_node.get(source) == "Access"
            and group_by_node.get(target) == "Data"
        )
        link = {
            "Source": source,
            "Target": target,
            "Type": "orthogonal",
            "LineColor": (
                "rgba(0,113,167,255)" if direct_access_to_data else "rgba(52,75,97,255)"
            ),
            "LineWidth": 2,
            "TargetArrowHead": {"Type": "Open"},
        }
        if len(directions) == 2:
            link["SourceArrowHead"] = {"Type": "Open"}
        if dependency:
            link["LineStyle"] = "dashed"
        if (
            not aggregate
            and len(uses) == 1
            and min(degree[source], degree[target]) == 1
        ):
            label = uses[0].get("Labels", {}).get("AutoRight", {}).get("Title", "")
            if label in {"HTTP", "HTTPS", "TLS"}:
                link["Labels"] = {"AutoRight": {"Title": label}}
        result.append(link)
    return result


def validate_drawing(diagram, node_ids):
    resources, links = diagram["Resources"], diagram["Links"]
    placed = Counter(
        child for item in resources.values() for child in item.get("Children", [])
    )
    pairs = {frozenset((link["Source"], link["Target"])) for link in links}
    if any(placed[node] != 1 for node in node_ids):
        raise ValueError("Cada recurso AWS debe aparecer una sola vez en el diagrama.")
    if len(links) > MAX_LINKS or len(links) != len(pairs):
        raise ValueError(
            "El diagrama contiene conexiones repetidas o demasiado densas."
        )
    if any(len(pair) != 2 or not pair <= resources.keys() for pair in pairs):
        raise ValueError(
            "Cada línea del diagrama debe conectar dos elementos visibles."
        )
    titles = [item.get("Title", "") for item in resources.values()]
    titles.extend(
        label["Title"] for link in links for label in link.get("Labels", {}).values()
    )
    if any(POINT_SEPARATOR.search(title) for title in titles):
        raise ValueError("El diagrama contiene un separador con punto.")


def arrange_awsdac(diagram):
    resources = diagram["Resources"]
    node_ids = resources["Canvas"]["Children"]
    nodes = {node: resources[node] for node in node_ids}
    placement = {node: _group_for(item["Type"]) for node, item in nodes.items()}
    group_by_node = {node: group for node, (group, _) in placement.items()}
    links = _drawing_links(diagram["Links"], group_by_node)
    drawing = {
        "Canvas": {"Type": "AWS::Diagram::Canvas", "Children": [CLOUD]},
        CLOUD: {
            "Type": "AWS::Diagram::Cloud",
            "Title": "Arquitectura AWS",
            "Direction": "vertical",
            "Align": "expand",
            "Children": [],
        },
    }
    for group, title, _ in GROUPS:
        children = sorted(
            (node for node in nodes if group_by_node[node] == group),
            key=lambda node: (placement[node][1], node),
        )
        if not children:
            continue
        # Bound the width of groups with many resources before measuring the canvas.
        use_rows = len(children) > 4
        if use_rows:
            group_rows = []
            for offset in range(0, len(children), 4):
                row = f"{group}Row{offset // 4 + 1}"
                drawing[row] = {
                    "Type": "AWS::Diagram::HorizontalStack",
                    "Children": children[offset : offset + 4],
                }
                group_rows.append(row)
            children = group_rows
        drawing[group] = {
            "Type": "AWS::Diagram::Resource",
            "Title": title,
            "Direction": "vertical" if use_rows else "horizontal",
            "BorderColor": "rgba(209,219,229,255)",
            "FillColor": "rgba(249,251,253,255)",
            "TitleColor": "rgba(35,47,62,255)",
            "Children": children,
        }
    for row, groups in (
        ("ServiceRow", ("Access", "Compute", "Network")),
        ("DataRow", ("Data", "Security", "Observability")),
    ):
        children = [group for group in groups if group in drawing]
        if children:
            drawing[row] = {
                "Type": "AWS::Diagram::HorizontalStack",
                "Align": "expand",
                "Children": children,
            }
            drawing[CLOUD]["Children"].append(row)
    for node, item in nodes.items():
        drawing[node] = {
            "Type": SERVICE_ICONS.get(item["Type"], item["Type"]),
            "Title": _title(item),
            "Options": {"GroupingOffset": True},
        }
    result = {**diagram, "Resources": drawing, "Links": links}
    validate_drawing(result, node_ids)
    return result


def arrange_saved_awsdac(source):
    diagram = yaml.safe_load(source)["Diagram"]
    if CLOUD in diagram["Resources"]:
        return source
    return yaml.safe_dump(
        {"Diagram": arrange_awsdac(diagram)}, sort_keys=False, allow_unicode=True
    )
