"use strict";

const SVG_NS = "http://www.w3.org/2000/svg";

function svgElement(tag, attributes, text) {
    const element = document.createElementNS(
        SVG_NS, tag
    );

    for (const [key, value] of Object.entries(attributes)) {
        element.setAttribute(key, value);
    }

    if (text !== undefined) {
        element.textContent = text;
    }

    return element;
}

function setText(id, value) {
    document.getElementById(id).textContent = value;
}

function temperature(value) {
    return Number(value).toFixed(1) + " °C";
}

function renderChart(records) {
    const svg = document.getElementById("weather-chart");

    svg.replaceChildren();

    const width = 800;
    const height = 320;

    const left = 55;
    const right = 30;
    const top = 25;
    const bottom = 45;

    const plotWidth = width - left - right;
    const plotHeight = height - top - bottom;

    const maximum = Math.max(
        ...records.map(row => row.max_temperature)
    );

    const minimum = Math.min(
        ...records.map(row => row.min_temperature)
    );

    const upper = Math.ceil((maximum + 1) / 5) * 5;
    const lower = Math.floor((minimum - 1) / 5) * 5;

    const x = index =>
        left + index * plotWidth / (records.length - 1);

    const y = value =>
        top + (upper - value) * plotHeight / (upper - lower);

    const tickStep = Math.max(
        5,
        Math.ceil((upper - lower) / 30) * 5
    );

    // Horizontal grid lines and temperature labels
    for (let value = lower; value <= upper; value += tickStep) {
        svg.appendChild(svgElement("line", {
            x1: left,
            y1: y(value),
            x2: width - right,
            y2: y(value),
            stroke: "#334155",
            "stroke-dasharray": "4 4"
        }));

        svg.appendChild(svgElement("text", {
            x: left - 10,
            y: y(value) + 4,
            fill: "#94a3b8",
            "font-size": 12,
            "text-anchor": "end"
        }, value + "°C"));
    }

    // Date labels
    records.forEach((row, index) => {
        svg.appendChild(svgElement("text", {
            x: x(index),
            y: height - 15,
            fill: "#94a3b8",
            "font-size": 12,
            "text-anchor": "middle"
        }, row.date.slice(5)));
    });

    const series = [
        {
            key: "max_temperature",
            color: "#fb923c",
            label: "최고 기온"
        },
        {
            key: "mean_temperature",
            color: "#4ade80",
            label: "평균 기온"
        },
        {
            key: "min_temperature",
            color: "#60a5fa",
            label: "최저 기온"
        }
    ];

    // Temperature lines and points
    series.forEach(item => {
        const points = records.map((row, index) =>
            `${x(index)},${y(row[item.key])}`
        ).join(" ");

        svg.appendChild(svgElement("polyline", {
            points: points,
            fill: "none",
            stroke: item.color,
            "stroke-width": 3,
            "stroke-linejoin": "round",
            "stroke-linecap": "round"
        }));

        records.forEach((row, index) => {
            const circle = svgElement("circle", {
                cx: x(index),
                cy: y(row[item.key]),
                r: 5,
                fill: item.color
            });

            const tooltip = svgElement(
                "title",
                {},
                `${row.date} ${item.label}: ` +
                temperature(row[item.key])
            );

            circle.appendChild(tooltip);
            svg.appendChild(circle);
        });
    });
}

function renderTable(records) {
    const tbody = document.getElementById("weather-table");

    tbody.replaceChildren();

    records.forEach(row => {
        const tr = document.createElement("tr");

        const values = [
            row.date,
            temperature(row.max_temperature),
            temperature(row.mean_temperature),
            temperature(row.min_temperature)
        ];

        values.forEach(value => {
            const td = document.createElement("td");
            td.textContent = value;
            tr.appendChild(td);
        });

        tbody.appendChild(tr);
    });
}

async function loadWeather() {
    try {
        const response = await fetch("/api/historical", {
            cache: "no-store"
        });

        if (!response.ok) {
            throw new Error("Historical API unavailable");
        }

        const data = await response.json();
        const records = data.readings;

        if (!Array.isArray(records) || records.length !== 7) {
            throw new Error("Invalid historical records");
        }

        const maximum = Math.max(
            ...records.map(row => row.max_temperature)
        );

        const minimum = Math.min(
            ...records.map(row => row.min_temperature)
        );

        const average = records.reduce(
            (sum, row) => sum + row.mean_temperature,
            0
        ) / records.length;

        setText("weather-max", temperature(maximum));
        setText("weather-min", temperature(minimum));
        setText("weather-mean", temperature(average));

        setText(
            "weather-period",
            records[0].date + " ~ " +
            records[records.length - 1].date +
            " · 서울"
        );

        setText(
            "weather-fetched",
            data.fetched_at
        );

        const source = document.getElementById(
            "weather-source"
        );

        source.href = data.source_url;
        source.textContent = data.source_name;

        renderChart(records);
        renderTable(records);

        setText(
            "weather-message",
            "그래프의 점에 마우스를 올리면 상세 기온을 확인할 수 있습니다."
        );

    } catch (error) {
        setText(
            "weather-message",
            "과거 날씨 데이터를 표시할 수 없습니다."
        );

        console.error(error);
    }
}

document.addEventListener(
    "DOMContentLoaded",
    loadWeather
);
